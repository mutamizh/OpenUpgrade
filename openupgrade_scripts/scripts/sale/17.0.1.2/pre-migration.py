# Copyright 2025 Tecnativa - Pedro M. Baeza
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from openupgradelib import openupgrade


def fix_sale_line_uom_category_mismatches(env):
    """
    Fix sale order lines where the product_uom is in a different category
    than the product's uom_id. This causes errors during product_qty
    computation in Odoo 17 delivery module.
    """
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE sale_order_line
        SET product_uom = subq.product_uom_id
        FROM (
            SELECT sol.id as sol_id, pt.uom_id as product_uom_id
            FROM sale_order_line sol
            JOIN product_product pp ON sol.product_id = pp.id
            JOIN product_template pt ON pp.product_tmpl_id = pt.id
            JOIN uom_uom u1 ON sol.product_uom = u1.id
            JOIN uom_uom u2 ON pt.uom_id = u2.id
            WHERE u1.category_id != u2.category_id
        ) subq
        WHERE sale_order_line.id = subq.sol_id
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    # Fix UoM category mismatches before any other operations
    fix_sale_line_uom_category_mismatches(env)
    openupgrade.copy_columns(env.cr, {"sale_order": [("state", None, None)]})
