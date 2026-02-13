from openupgradelib import openupgrade


def fix_purchase_line_uom_category_mismatches(env):
    """
    Fix purchase order lines where the product_uom is in a different category
    than the product's uom_id. This causes errors during UoM conversion
    computations in Odoo 17.
    """
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE purchase_order_line
        SET product_uom = subq.product_uom_id
        FROM (
            SELECT pol.id as pol_id, pt.uom_id as product_uom_id
            FROM purchase_order_line pol
            JOIN product_product pp ON pol.product_id = pp.id
            JOIN product_template pt ON pp.product_tmpl_id = pt.id
            JOIN uom_uom u1 ON pol.product_uom = u1.id
            JOIN uom_uom u2 ON pt.uom_id = u2.id
            WHERE u1.category_id != u2.category_id
        ) subq
        WHERE purchase_order_line.id = subq.pol_id
        """,
    )


@openupgrade.migrate()
def migrate(env, version=None):
    # Fix UoM category mismatches before any other operations
    fix_purchase_line_uom_category_mismatches(env)
    if not openupgrade.column_exists(env.cr, "purchase_order_line", "discount"):
        openupgrade.logged_query(
            env.cr,
            "ALTER TABLE purchase_order_line ADD COLUMN discount FLOAT DEFAULT 0",
        )
        openupgrade.logged_query(
            env.cr,
            "ALTER TABLE purchase_order_line ALTER COLUMN discount DROP DEFAULT",
        )
