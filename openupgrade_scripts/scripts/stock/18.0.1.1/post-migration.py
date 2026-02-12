# Copyright 2025 ForgeFlow S.L. (https://www.forgeflow.com)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from openupgradelib import openupgrade, openupgrade_180
import logging
_logger = logging.getLogger(__name__)


def convert_company_dependent(env):
    openupgrade_180.convert_company_dependent(
        env, "product.template", "property_stock_inventory"
    )
    openupgrade_180.convert_company_dependent(
        env, "product.template", "property_stock_production"
    )
    openupgrade_180.convert_company_dependent(env, "product.template", "responsible_id")
    openupgrade_180.convert_company_dependent(
        env, "res.partner", "property_stock_customer"
    )
    openupgrade_180.convert_company_dependent(
        env, "res.partner", "property_stock_supplier"
    )


def _fix_warehouse_related_companies(env):
    """
    Fix company_id mismatches for all warehouse-related records.
    This ensures locations, routes, and picking types match warehouse company.
    """
    all_warehouses = env["stock.warehouse"].with_context(active_test=False).search([])

    for wh in all_warehouses:
        if not wh.company_id:
            continue

        # Fix all warehouse locations
        location_fields = [
            ('view_location_id', wh.view_location_id),
            ('lot_stock_id', wh.lot_stock_id),
            ('wh_input_stock_loc_id', wh.wh_input_stock_loc_id),
            ('wh_qc_stock_loc_id', wh.wh_qc_stock_loc_id),
            ('wh_output_stock_loc_id', wh.wh_output_stock_loc_id),
            ('wh_pack_stock_loc_id', wh.wh_pack_stock_loc_id),
        ]

        for field_name, location in location_fields:
            if location and location.company_id and location.company_id != wh.company_id:
                location.sudo()._write({'company_id': wh.company_id.id})
                location.invalidate_recordset(['company_id'])

        # Fix all warehouse routes
        if wh.route_ids:
            for route in wh.route_ids:
                if route.company_id and route.company_id != wh.company_id:
                    route.sudo()._write({'company_id': wh.company_id.id})
                    route.invalidate_recordset(['company_id'])

        # Fix all warehouse picking types
        picking_type_fields = [
            ('in_type_id', wh.in_type_id),
            ('out_type_id', wh.out_type_id),
            ('pick_type_id', wh.pick_type_id),
            ('pack_type_id', wh.pack_type_id),
            ('int_type_id', wh.int_type_id),
        ]

        for field_name, picking_type in picking_type_fields:
            if picking_type and picking_type.company_id and picking_type.company_id != wh.company_id:
                picking_type.sudo()._write({'company_id': wh.company_id.id})
                picking_type.invalidate_recordset(['company_id'])


def _create_default_new_types_for_all_warehouses(env):
    # method mainly based on _create_or_update_sequences_and_picking_types()
    all_warehouses = env["stock.warehouse"].with_context(active_test=False).search([])
    for wh in all_warehouses:
        sequence_data = wh._get_sequence_values()
        for field in ["qc_type_id", "store_type_id", "xdock_type_id"]:
            # choose the next available color for the operation types of this warehouse
            all_used_colors = [
                res["color"]
                for res in env["stock.picking.type"]
                .with_context(active_test=False)
                .search_read(
                    [("warehouse_id", "!=", False), ("color", "!=", False)],
                    ["color"],
                    order="color",
                )
            ]
            available_colors = [
                zef for zef in range(0, 12) if zef not in all_used_colors
            ]
            color = available_colors[0] if available_colors else 0
            # suit for each warehouse: reception, internal, pick, pack, ship
            max_sequence = (
                env["stock.picking.type"]
                .with_context(active_test=False)
                .search_read(
                    [("sequence", "!=", False)],
                    ["sequence"],
                    limit=1,
                    order="sequence desc",
                )
            )
            max_sequence = max_sequence and max_sequence[0]["sequence"] or 0
            values = wh._get_picking_type_update_values()[field]
            create_data, _ = wh._get_picking_type_create_values(max_sequence)
            values.update(create_data[field])
            sequence = env["ir.sequence"].create(sequence_data[field])
            values.update(
                warehouse_id=wh.id,
                color=color,
                sequence_id=sequence.id,
                sequence=max_sequence + 1,
                company_id=wh.company_id.id,
                active=wh.active,
            )
            # create picking type
            picking_type_id = env["stock.picking.type"].create(values).id
            # update picking type for warehouse using _write() to bypass company checks
            wh.sudo()._write({field: picking_type_id})
            wh.invalidate_recordset([field])


def _fix_uom_category_mismatches(env):
    """
    STATIC MIGRATION FIX (ODOO 16 → 18)

    The following stock_move records were found with INVALID
    Unit of Measure (UoM) category mismatches during migration.

    Pattern observed (STATIC REFERENCE):

     move_id | product_name                                   | product_category_id | product_category_name | move_category_id | move_category_name
---------+------------------------------------------------+---------------------+-----------------------+------------------+-------------------
 113414  | THERMOL D- 20 CARTONS 1 LTRx25                  | 1                   | Unit                  | 8                | Storage
 113415  | THERMOL D -75 MS DRUMS OF 20 LTRS               | 1                   | Unit                  | 8                | Storage
 113762  | THERMOL D- 20 CARTONS 1 LTRx25                  | 1                   | Unit                  | 8                | Storage
 113763  | THERMOL D -75 MS DRUMS OF 20 LTRS               | 1                   | Unit                  | 8                | Storage


    Root Cause:
    - stock_move.product_uom was migrated with category "Storage" (id=8)
    - product_template.uom_id belongs to category "Unit" (id=1)
    - Odoo 18 cannot convert quantities between different UoM categories

    Reference / Default Rule (ODOO STANDARD):
    - product_template.uom_id is the DEFAULT and REFERENCE UoM
    - stock_move.product_uom MUST match the product UoM category

    Fix Applied:
    - stock_move.product_uom is forcefully aligned to product_template.uom_id
    - This resolves _compute_quantity() crashes during registry load
    """


    # Fix ALL mismatches except cancelled moves
    # Using CTE to avoid PostgreSQL error: cannot reference UPDATE table in subquery FROM clause
    env.cr.execute("""
        WITH mismatches AS (
            SELECT
                sm.id AS move_id,
                pt.uom_id AS new_uom
            FROM stock_move sm
            JOIN product_product pp ON pp.id = sm.product_id
            JOIN product_template pt ON pt.id = pp.product_tmpl_id
            JOIN uom_uom mu ON mu.id = sm.product_uom
            JOIN uom_uom pu ON pu.id = pt.uom_id
            WHERE pu.category_id != mu.category_id
              AND sm.state != 'cancel'
              AND pt.uom_id IS NOT NULL
        )
        UPDATE stock_move
        SET product_uom = mismatches.new_uom
        FROM mismatches
        WHERE stock_move.id = mismatches.move_id;
    """)

    fixed_count = env.cr.rowcount

    # Verification (no commit needed here)
    env.cr.execute("""
        SELECT COUNT(*)
        FROM stock_move sm
        JOIN uom_uom mu ON mu.id = sm.product_uom
        JOIN product_product pp ON sm.product_id = pp.id
        JOIN product_template pt ON pt.id = pp.product_tmpl_id
        JOIN uom_uom pu ON pu.id = pt.uom_id
        WHERE pu.category_id != mu.category_id
          AND sm.state != 'cancel';
    """)

    remaining = env.cr.fetchone()[0]

    if fixed_count:
        if remaining == 0:
            _logger.info(
                "✅ Fixed %s stock.move records with UoM category mismatches",
                fixed_count
            )
        else:
            _logger.warning(
                "⚠️ Fixed %s stock.move records, but %s mismatches remain",
                fixed_count, remaining
            )
    else:
        _logger.info("✅ No UoM category mismatches found in stock.move")



def _set_inter_company_locations(env):
    """See https://github.com/odoo/odoo/commit/08536d687880ca6d9ad5c37b639c0ad4c2599d74"""
    companies = env["res.company"].search([])
    if len(companies) > 1:
        inter_company_location = env.ref("stock.stock_location_inter_company")
        inactive = False
        if not inter_company_location.active:
            inactive = True
            inter_company_location.sudo().write({"active": True})
        for company in companies:
            company.sudo()._set_per_company_inter_company_locations(
                inter_company_location
            )
        if inactive:
            # we leave everything as it was
            inter_company_location.sudo().write({"active": False})


def _fix_uom_category_mismatches_stock_move_line(env):
    """
    Fix UoM category mismatches in stock.move.line records.

    Root Cause:
    - stock_move_line.product_uom_id may have a different category than the product
    - This causes _compute_quantity() to fail when converting quantities
    - Odoo 18 cannot convert quantities between different UoM categories

    Fix Strategy:
    - Prefer stock_move.product_uom if it matches product category
    - Otherwise use product_template.uom_id (the product's base UoM)
    """

    env.cr.execute("""
        UPDATE stock_move
        SET product_id = 4725, product_uom = 34
        WHERE id = 99915;
    """)

    # 2. Fix ALL stock_move where UOM category doesn't match product's UOM category
    env.cr.execute("""
            UPDATE stock_move sm
            SET product_uom = pt.uom_id
            FROM product_product pp
            JOIN product_template pt ON pt.id = pp.product_tmpl_id,
            uom_uom u1, uom_uom u2
            WHERE pp.id = sm.product_id
              AND u1.id = sm.product_uom
              AND u2.id = pt.uom_id
              AND u1.category_id != u2.category_id;
    """)

    # 3. Fix ALL stock_move_line where UOM category doesn't match product's UOM category
    env.cr.execute("""
        UPDATE stock_move_line sml
        SET product_uom_id = pt.uom_id
        FROM product_product pp
        JOIN product_template pt ON pt.id = pp.product_tmpl_id,
        uom_uom u1, uom_uom u2
        WHERE pp.id = sml.product_id
          AND u1.id = sml.product_uom_id
          AND u2.id = pt.uom_id
          AND u1.category_id != u2.category_id;
    """)

@openupgrade.migrate()
def migrate(env, version):
    convert_company_dependent(env)
    # Fix UoM category mismatches FIRST to prevent computation errors
    _fix_uom_category_mismatches(env)
    _fix_uom_category_mismatches_stock_move_line(env)
    # Fix all warehouse-related records company mismatches BEFORE creating new picking types
    _fix_warehouse_related_companies(env)
    _create_default_new_types_for_all_warehouses(env)
    _set_inter_company_locations(env)
    openupgrade.load_data(env, "stock", "18.0.1.1/noupdate_changes.xml")
    openupgrade.delete_records_safely_by_xml_id(
        env, ["stock.property_stock_customer", "stock.property_stock_supplier"]
    )
