from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

POST_INFO = """<?xml version="1.0" encoding="UTF-8"?><postInfo timestamp="2026-12-18T04:06:06.097">
<post isPostPoint="1" zipCode="1082"><ID>105918</ID><name>908 sz. automata - Corvin Pláza</name><city>Budapest</city>
<street><name>Futó</name><type>utca</type><houseNumber>37</houseNumber></street>
<gpsData><WGSLat>47,486111</WGSLat><WGSLon>19,072222</WGSLon></gpsData><ServicePointType>CS</ServicePointType></post>
<post isPostPoint="1" zipCode="2120"><ID>505107</ID><name>Dunakeszi 1 posta</name><city>Dunakeszi</city>
<street><name>Fő</name><type>út</type><houseNumber>26</houseNumber></street><ServicePointType>PM</ServicePointType></post>
<post isPostPoint="0" zipCode="6000"><ID>1</ID><name>Closed point</name><ServicePointType>PP</ServicePointType></post>
</postInfo>""".encode()


class MockResponse:
    content = POST_INFO

    def raise_for_status(self):
        pass


@tagged('post_install', '-at_install')
class TestMplPickupPoint(TransactionCase):

    def test_update_pickup_points(self):
        Point = self.env['mpl.pickup.point']
        Point.with_context(active_test=False).search([]).unlink()
        old = Point.create({'name': "Old point", 'mpl_id': '999', 'point_type': 'PP'})
        corvin = Point.create({'name': "Old name", 'mpl_id': '105918', 'point_type': 'CS'})
        with patch('odoo.addons.delivery_mpl.models.mpl_pickup_point.requests.get', return_value=MockResponse()):
            Point._update_pickup_points()
        self.assertFalse(old.active)
        self.assertEqual(corvin.name, "908 sz. automata - Corvin Pláza")
        self.assertEqual(corvin.street, "Futó utca 37")
        self.assertAlmostEqual(corvin.latitude, 47.486111)
        self.assertEqual(corvin.display_name, "908 sz. automata - Corvin Pláza (1082 Budapest, Futó utca 37)")
        points = Point.search([])
        self.assertEqual(sorted(points.mapped('mpl_id')), ['105918', '505107'])
        self.assertEqual(Point.name_search('Dunakeszi')[0][0], points.filtered(lambda p: p.mpl_id == '505107').id)
