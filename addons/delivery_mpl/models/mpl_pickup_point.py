import logging

import requests
from lxml import etree

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Public data service of Magyar Posta (Partner Extra): post offices, PostaPonts and parcel
# terminals, refreshed daily. See https://posta.hu/partnerextra_description_eng
MPL_PICKUP_POINTS_URL = 'https://httpmegosztas.posta.hu/PartnerExtra/Out/PostInfo3.xml'
MPL_PICKUP_POINT_TYPES = [
    ('PM', "Post Office"),
    ('PP', "PostaPont"),
    ('CS', "Parcel Terminal"),
]


class MplPickupPoint(models.Model):
    _name = 'mpl.pickup.point'
    _description = "MPL Pickup Point"
    _order = 'zip, name'
    _rec_names_search = ['name', 'zip', 'city', 'street']

    name = fields.Char(required=True, help="Name of the pickup point, as MPL expects it in the shipments.")
    mpl_id = fields.Char(string="MPL ID", required=True, index=True)
    point_type = fields.Selection(MPL_PICKUP_POINT_TYPES, string="Type", required=True, index=True)
    zip = fields.Char()
    city = fields.Char()
    street = fields.Char()
    latitude = fields.Float(digits=(10, 7))
    longitude = fields.Float(digits=(10, 7))
    active = fields.Boolean(default=True)

    _mpl_id_uniq = models.Constraint('UNIQUE(mpl_id)', "An MPL pickup point with this ID already exists.")

    @api.depends('name', 'zip', 'city', 'street')
    def _compute_display_name(self):
        for point in self:
            address = ', '.join(filter(None, [' '.join(filter(None, [point.zip, point.city])), point.street]))
            point.display_name = '%s (%s)' % (point.name, address) if address else point.name

    @api.model
    def _parse_pickup_points(self, content):
        """ Return the values of the pickup points of a Partner Extra PostInfo file. """
        root = etree.fromstring(content, parser=etree.XMLParser(resolve_entities=False, no_network=True))
        points = []
        for post in root.iterfind('post'):
            mpl_id = post.findtext('ID')
            point_type = post.findtext('ServicePointType')
            if not mpl_id or point_type not in dict(MPL_PICKUP_POINT_TYPES) or post.get('isPostPoint') != '1':
                continue
            street = ' '.join(filter(None, [
                post.findtext('street/name'), post.findtext('street/type'), post.findtext('street/houseNumber'),
            ]))
            points.append({
                'mpl_id': mpl_id,
                'name': post.findtext('name'),
                'point_type': point_type,
                'zip': post.get('zipCode'),
                'city': post.findtext('city'),
                'street': street,
                'latitude': float((post.findtext('gpsData/WGSLat') or '0').replace(',', '.')),
                'longitude': float((post.findtext('gpsData/WGSLon') or '0').replace(',', '.')),
            })
        return points

    @api.model
    def _update_pickup_points(self):
        """ Download the pickup points of Magyar Posta: create the new ones, update the existing
        ones and archive the ones that are not in the list anymore. """
        try:
            response = requests.get(MPL_PICKUP_POINTS_URL, timeout=60)
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            _logger.warning("Could not download the MPL pickup points: %s", e)
            raise UserError(self.env._("Could not download the MPL pickup points. Please try again later.")) from e
        values_list = self._parse_pickup_points(response.content)
        if not values_list:
            raise UserError(self.env._("The list of MPL pickup points is empty."))
        existing = {point.mpl_id: point for point in self.with_context(active_test=False).search([])}
        to_create = []
        for values in values_list:
            point = existing.pop(values['mpl_id'], None)
            if point:
                values['active'] = True
                if any(point[key] != value for key, value in values.items()):
                    point.write(values)
            else:
                to_create.append(values)
        self.create(to_create)
        self.browse([point.id for point in existing.values() if point.active]).active = False
        _logger.info("MPL pickup points: %s created, %s archived", len(to_create), len(existing))
        return True

    def action_update_pickup_points(self):
        self.env['mpl.pickup.point']._update_pickup_points()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("The MPL pickup points are up to date."),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
