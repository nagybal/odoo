from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import MplCommon


@tagged('post_install', '-at_install')
class TestDeliveryMpl(MplCommon):

    def _create_order(self, partner, quantity=4.0):
        return self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': quantity})],
        })

    def test_load_list_prices(self):
        rules = self.carrier.price_rule_ids.sorted('sequence')
        self.assertEqual(rules.mapped('max_value'), [2, 5, 10, 20, 30, 31.5])
        # 3140 HUF gross list price for 2 kg, 27% VAT
        self.assertAlmostEqual(rules[0].list_base_price, 2472.44)
        self.assertEqual(self.carrier.country_ids, self.hu)

        self.carrier.write({'mpl_basic_service': 'A_177_MPC', 'mpl_delivery_mode': 'PM'})
        self.carrier.action_mpl_load_list_prices()
        # Postal parcels are VAT exempt
        self.assertEqual(self.carrier.price_rule_ids.sorted('sequence')[0].list_base_price, 2735)

        self.carrier.write({'mpl_basic_service': 'A_125_HAR', 'mpl_delivery_mode': 'HA'})
        with self.assertRaises(UserError):
            self.carrier.action_mpl_load_list_prices()

    def test_delivery_mode_constraint(self):
        with self.assertRaises(ValidationError):
            self.carrier.write({'mpl_basic_service': 'A_13_EMS', 'mpl_delivery_mode': 'PP'})
        with self.assertRaises(ValidationError):
            self.carrier.write({'mpl_basic_service': 'A_177_MPC', 'mpl_delivery_mode': 'CS'})

    def test_rate_shipment(self):
        order = self._create_order(self.partner_hu, quantity=8.0)  # 4 kg
        res = self.carrier.rate_shipment(order)
        self.assertTrue(res['success'])
        self.assertAlmostEqual(res['price'], 2724.41)  # 3460 HUF gross for 5 kg

        self.carrier.mpl_fragile = True
        res = self.carrier.rate_shipment(order)
        self.assertAlmostEqual(res['price'], 2724.41 * 1.75, places=2)

    def test_rate_shipment_errors(self):
        res = self.carrier.rate_shipment(self._create_order(self.partner_de))
        self.assertFalse(res['success'])
        self.assertIn("only delivers in Hungary", res['error_message'])

        res = self.carrier.rate_shipment(self._create_order(self.partner_hu, quantity=100.0))  # 50 kg
        self.assertFalse(res['success'])

    def test_prepare_domestic_shipment(self):
        picking = self._create_picking(self.partner_hu)
        shipment = self.carrier._mpl_prepare_shipment(picking, self.carrier._mpl_get_packages(picking))
        self.assertEqual(shipment['developer'], 'Odoo')
        self.assertEqual(shipment['webshopId'], picking.name)
        self.assertEqual(shipment['sender']['agreement'], '87654321')
        self.assertEqual(shipment['sender']['contact']['phone'], '+36301234567')
        self.assertEqual(shipment['sender']['address'], {
            'postCode': '1011', 'city': 'Budapest', 'address': 'Fő utca 1.'})
        self.assertEqual(shipment['recipient']['address'], {
            'postCode': '6000', 'city': 'Kecskemét', 'address': 'Petőfi Sándor utca 12.'})
        self.assertEqual(shipment['recipient']['contact']['phone'], '+36209876543')
        self.assertEqual(len(shipment['item']), 1)
        item = shipment['item'][0]
        self.assertEqual(item['weight'], {'value': 2000, 'unit': 'G'})
        self.assertEqual(item['services'], {'basic': 'A_175_UZL', 'deliveryMode': 'HA', 'extra': ['K_ORZ']})
        self.assertNotIn('customs', item)

    def test_prepare_pickup_point_shipment(self):
        self.carrier.mpl_delivery_mode = 'CS'
        picking = self._create_picking(self.partner_hu)
        packages = self.carrier._mpl_get_packages(picking)
        with self.assertRaisesRegex(UserError, "pickup point"):
            self.carrier._mpl_prepare_shipment(picking, packages)
        point = self.env['mpl.pickup.point'].create({
            'name': "908 sz. automata - Corvin Pláza", 'mpl_id': '105918', 'point_type': 'CS'})
        picking.write({'mpl_pickup_point_id': point.id, 'mpl_parcel_size': 'M'})
        shipment = self.carrier._mpl_prepare_shipment(picking, packages)
        self.assertEqual(shipment['recipient']['address']['parcelPickupSite'], "908 sz. automata - Corvin Pláza")
        self.assertEqual(shipment['item'][0]['size'], 'M')

    def test_prepare_shipment_errors(self):
        picking = self._create_picking(self.partner_hu, quantity=90.0)  # 45 kg
        with self.assertRaisesRegex(UserError, "over the 40 kg limit"):
            self.carrier._mpl_prepare_shipment(picking, self.carrier._mpl_get_packages(picking))

        self.partner_hu.street = False
        picking = self._create_picking(self.partner_hu)
        with self.assertRaisesRegex(UserError, "Set the street"):
            self.carrier._mpl_prepare_shipment(picking, self.carrier._mpl_get_packages(picking))

    def test_bulky_parcel(self):
        self.assertTrue(self.carrier._mpl_is_bulky({'length': 1300, 'width': 300, 'height': 200}))
        self.assertTrue(self.carrier._mpl_is_bulky({'length': 700, 'width': 650, 'height': 200}))
        self.assertFalse(self.carrier._mpl_is_bulky({'length': 1200, 'width': 600, 'height': 600}))
        self.carrier.mpl_basic_service = 'A_177_MPC'
        self.assertTrue(self.carrier._mpl_is_bulky({'length': 900, 'width': 600, 'height': 400}))
        self.assertFalse(self.carrier._mpl_is_bulky({'length': 900, 'width': 500, 'height': 400}))

    def test_prepare_european_shipment(self):
        self.carrier.write({'mpl_basic_service': 'A_125_HAR', 'mpl_delivery_mode': 'HA'})
        picking = self._create_picking(self.partner_de, quantity=9.3)  # 4650 g
        shipment = self.carrier._mpl_prepare_shipment(picking, self.carrier._mpl_get_packages(picking))
        self.assertEqual(shipment['recipient']['address'], {
            'postCode': '10115', 'city': 'Berlin', 'address': 'Hauptstraße 5', 'countryCode': 'DE'})
        item = shipment['item'][0]
        self.assertEqual(item['weight']['value'], 4650)
        self.assertEqual(item['services']['extra'], [])
        self.assertNotIn('customs', item)

    def test_prepare_customs_shipment(self):
        self.carrier.write({'mpl_basic_service': 'A_13_EMS', 'mpl_delivery_mode': 'HA'})
        picking = self._create_picking(self.partner_ch)
        shipment = self.carrier._mpl_prepare_shipment(picking, self.carrier._mpl_get_packages(picking))
        item = shipment['item'][0]
        self.assertEqual(item['size'], 'PACK')
        self.assertEqual(len(item['customs']), 1)
        customs = item['customs'][0]
        self.assertEqual(customs['produceName'], "Herbal tea")
        self.assertEqual(customs['produceCount'], 4)
        self.assertEqual(customs['tariffCode'], '09021000')
        self.assertEqual(customs['weightValue'], 2000)
        self.assertEqual(item['services']['customsValueCurrency'], 'HUF')
        self.assertEqual(item['services']['produceContent'], '11')

        self.product.hs_code = False
        with self.assertRaisesRegex(UserError, "HS code"):
            self.carrier._mpl_prepare_shipment(picking, self.carrier._mpl_get_packages(picking))

    def test_format_phone(self):
        self.assertEqual(self.carrier._mpl_format_phone("06 (30) 123-4567"), '+36301234567')
        self.assertEqual(self.carrier._mpl_format_phone("+36 1 234 5678 / 123"), '+3612345678123')
        self.assertEqual(len(self.carrier._mpl_format_phone("+36 1 234 5678 / 12345")), 14)
        self.assertIsNone(self.carrier._mpl_format_phone(False))

    def test_send_cancel_close(self):
        picking = self._create_picking(self.partner_hu)
        responses = {('POST', 'shipments'): (200, self.created_shipment())}
        with self.patch_mpl(responses) as calls:
            picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.carrier_tracking_ref, 'JJH30000000000001')
        self.assertAlmostEqual(picking.carrier_price, 2472.44)
        method, path, body, headers = calls[0]
        self.assertEqual((method, path), ('POST', 'shipments'))
        self.assertEqual(headers['X-Accounting-Code'], '12345678')
        self.assertEqual(body[0]['webshopId'], picking.name)
        label = self.env['ir.attachment'].search([
            ('res_model', '=', 'stock.picking'), ('res_id', '=', picking.id)])
        self.assertEqual(label.raw.content, b'%PDF-label')
        self.assertIn('JJH30000000000001', self.carrier.get_tracking_link(picking))

        with self.patch_mpl() as calls:
            picking.cancel_shipment()
        self.assertEqual(calls[0][:2], ('DELETE', 'shipments/JJH30000000000001'))
        self.assertFalse(picking.carrier_tracking_ref)

        picking.carrier_tracking_ref = 'JJH30000000000001'
        self.assertEqual(self.carrier.mpl_open_picking_count, 1)
        responses = {('POST', 'shipments/close'): (200, [{
            'manifest': 'JVBERi0=',
            'trackingNrPrices': [{'trackingNumber': 'JJH30000000000001', 'price': 3140}],
        }])}
        with self.patch_mpl(responses) as calls:
            action = self.carrier.action_mpl_close_dispatch()
        self.assertEqual(calls[0][2]['trackingNumbers'], ['JJH30000000000001'])
        self.assertEqual(action['type'], 'ir.actions.act_url')
        self.assertTrue(picking.mpl_dispatch_closed)
        with self.assertRaisesRegex(UserError, "closed"):
            picking.cancel_shipment()

    def test_send_shipping_error(self):
        picking = self._create_picking(self.partner_hu)
        responses = {('POST', 'shipments'): (200, [{
            'errors': [{'code': 'E_ADDR', 'text': "Hibás cím", 'text_eng': "Wrong address"}],
        }])}
        with self.patch_mpl(responses), self.assertRaisesRegex(UserError, "E_ADDR: Wrong address"):
            self.carrier.send_shipping(picking)
        responses = {('POST', 'shipments'): (401, {'message': "Unauthorized"})}
        with self.patch_mpl(responses), self.assertRaisesRegex(UserError, "Unauthorized"):
            self.carrier.send_shipping(picking)
