from odoo import fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    mpl_pickup_point_id = fields.Many2one(
        'mpl.pickup.point', string="MPL Pickup Point",
        domain="[('point_type', '=', mpl_delivery_mode)]",
        help="Post office, PostaPont or parcel terminal where the recipient collects the parcel.")
    mpl_parcel_size = fields.Selection(
        [('S', "S (31 x 25 x 7 cm)"), ('M', "M (50 x 31 x 16 cm)"), ('L', "L (50 x 31 x 35 cm)")],
        string="MPL Parcel Terminal Size")
    mpl_dispatch_closed = fields.Boolean(string="MPL Dispatch List Closed", copy=False, readonly=True)
    mpl_delivery_mode = fields.Selection(related='carrier_id.mpl_delivery_mode')
