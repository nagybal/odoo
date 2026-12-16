import base64
import json
from contextlib import contextmanager
from unittest.mock import patch

from odoo.fields import Command
from odoo.tests import common


class MockResponse:

    def __init__(self, status_code, data):
        self.status_code = status_code
        self.text = json.dumps(data)
        self.content = self.text.encode()
        self._data = data

    def json(self):
        return self._data


class MplCommon(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hu = cls.env.ref('base.hu')
        cls.company = cls.env['res.company'].create({
            'name': "MPL Test Kft.",
            'currency_id': cls.env.ref('base.HUF').id,
            'country_id': cls.hu.id,
            'street': "Fő utca 1.",
            'zip': "1011",
            'city': "Budapest",
            'phone': "06 30 123 4567",
            'email': "info@example.com",
        })
        cls.env.ref('base.HUF').active = True
        cls.env.user.company_ids |= cls.company
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.picking_type_out = cls.warehouse.out_type_id

        cls.product = cls.env['product.product'].create({
            'name': "Herbal tea",
            'type': 'consu',
            'weight': 0.5,
            'list_price': 2000.0,
            'hs_code': '0902 1000',
        })
        delivery_product = cls.env['product.product'].create({
            'name': "MPL shipping",
            'type': 'service',
        })
        cls.carrier = cls.env['delivery.carrier'].create({
            'name': "MPL Business Parcel",
            'delivery_type': 'mpl',
            'product_id': delivery_product.id,
            'company_id': cls.company.id,
            'mpl_api_key': 'key',
            'mpl_api_secret': 'secret',
            'mpl_accounting_code': '12345678',
            'mpl_agreement_code': '87654321',
        })
        cls.carrier.action_mpl_load_list_prices()

        cls.partner_hu = cls.env['res.partner'].create({
            'name': "Kiss Anna",
            'street': "Petőfi Sándor utca 12.",
            'zip': "6000",
            'city': "Kecskemét",
            'country_id': cls.hu.id,
            'phone': "+36 20 987 6543",
            'email': "anna@example.com",
        })
        cls.partner_de = cls.env['res.partner'].create({
            'name': "Hans Muster",
            'street': "Hauptstraße 5",
            'zip': "10115",
            'city': "Berlin",
            'country_id': cls.env.ref('base.de').id,
        })
        cls.partner_ch = cls.env['res.partner'].create({
            'name': "Anna Muster",
            'street': "Bahnhofstrasse 1",
            'zip': "8001",
            'city': "Zürich",
            'country_id': cls.env.ref('base.ch').id,
        })

    def _create_picking(self, partner, carrier=None, quantity=4.0, product=None):
        product = product or self.product
        picking = self.env['stock.picking'].create({
            'partner_id': partner.id,
            'picking_type_id': self.picking_type_out.id,
            'carrier_id': (carrier or self.carrier).id,
            'move_ids': [Command.create({
                'product_id': product.id,
                'product_uom_qty': quantity,
                'location_id': self.picking_type_out.default_location_src_id.id,
                'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            })],
        })
        picking.action_confirm()
        picking.move_ids.quantity = quantity
        picking.move_ids.picked = True
        return picking

    @contextmanager
    def patch_mpl(self, responses=None):
        """ Replace the MPL API by canned responses, keyed by (method, path).
        The calls are stored in the yielded list. """
        responses = responses or {}
        calls = []

        def fake_post(url, **kwargs):
            return MockResponse(200, {'access_token': 'token'})

        def fake_request(method, url, json=None, params=None, **kwargs):
            path = url.split('v2/mplapi/', 1)[1]
            calls.append((method, path, json, kwargs['headers']))
            status, data = responses.get((method, path), (200, {}))
            if callable(data):
                data = data(json)
            return MockResponse(status, data)

        with patch('odoo.addons.delivery_mpl.models.mpl_request.requests.post', side_effect=fake_post), \
             patch('odoo.addons.delivery_mpl.models.mpl_request.requests.request', side_effect=fake_request):
            yield calls

    @staticmethod
    def created_shipment(tracking_number='JJH30000000000001', package_numbers=None):
        def response(shipments):
            return [{
                'webshopId': shipments[0]['webshopId'],
                'trackingNumber': tracking_number,
                'packageTrackingNumbers': package_numbers or [tracking_number],
                'label': base64.b64encode(b'%PDF-label').decode(),
                'errors': [],
            }]
        return response
