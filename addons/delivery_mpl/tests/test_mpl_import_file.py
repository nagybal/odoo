import io

import openpyxl

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import MplCommon
from odoo.addons.delivery_mpl.wizard.mpl_import_file import (
    MPL_DOMESTIC_HEADER,
    MPL_INTERNATIONAL_HEADER,
    MPL_SHEET_NAME,
)


@tagged('post_install', '-at_install')
class TestMplImportFile(MplCommon):

    def _generate(self, pickings, file_format='xlsx'):
        wizard = self.env['mpl.import.file'].with_context(
            active_model='stock.picking', active_ids=pickings.ids,
        ).create({'file_format': file_format})
        wizard.action_generate()
        return wizard.file_data.content

    def _read_xlsx(self, content):
        sheet = openpyxl.load_workbook(io.BytesIO(content)).worksheets[0]
        rows = [[cell if cell is not None else '' for cell in row] for row in sheet.iter_rows(values_only=True)]
        return sheet.title, rows

    def test_header_lengths(self):
        # Column counts of the sample import files of Magyar Posta
        self.assertEqual(len(MPL_DOMESTIC_HEADER), 43)
        self.assertEqual(len(MPL_INTERNATIONAL_HEADER), 48)

    def test_domestic_xlsx(self):
        picking = self._create_picking(self.partner_hu)
        title, rows = self._read_xlsx(self._generate(picking))
        self.assertEqual(title, MPL_SHEET_NAME)
        self.assertEqual(rows[0], MPL_DOMESTIC_HEADER)
        self.assertEqual(len(rows), 2)
        row = dict(zip(MPL_DOMESTIC_HEADER, rows[1]))
        self.assertEqual(row['Sorszám'], 1)
        self.assertEqual(row['Megállapodás'], 87654321)
        self.assertEqual(row['Feladó név'], "MPL Test Kft.")
        self.assertEqual(row['Feladó telefon'], '+3630-1234567')
        self.assertEqual(row['Feladó irányítószám'], 1011)
        self.assertEqual((row['Feladó közterület név'], row['Feladó közterület jelleg'], row['Feladó házszám']),
                         ("Fő", 'utca', '1.'))
        self.assertEqual(row['Címzett név'], "Kiss Anna")
        self.assertEqual(row['Címzett telefon'], '+3620-9876543')
        self.assertEqual((row['Címzett közterület név'], row['Címzett közterület jelleg'], row['Címzett házszám']),
                         ("Petőfi Sándor", 'utca', '12.'))
        self.assertEqual(row['Címzett közelebbi cím'], '')
        self.assertEqual(row['Alapszolgáltatás'], 'A_175_UZL')
        self.assertEqual(row['Tömeg'], 2000)
        self.assertEqual(row['Szolgaltatások'], 'K_ORZ')
        self.assertEqual(row['Szállítás módja'], 'HA')
        self.assertEqual(row['Őrzési idő'], 5)
        self.assertEqual(row['Ügyféladat 2'], picking.name)

    def test_domestic_csv(self):
        self.partner_hu.street = "Kossuth tér 3/B"
        content = self._generate(self._create_picking(self.partner_hu), file_format='csv')
        self.assertTrue(content.startswith('\ufeff'.encode()))
        self.assertTrue(content.endswith(b'\r\n'))
        lines = content.decode('utf-8-sig').split('\r\n')
        self.assertEqual(lines[0], ';'.join(MPL_DOMESTIC_HEADER))
        row = dict(zip(MPL_DOMESTIC_HEADER, lines[1].split(';')))
        self.assertEqual(len(lines[1].split(';')), 43)
        self.assertEqual(row['Címzett közterület jelleg'], 'tér')
        self.assertEqual(row['Címzett házszám'], '3/B')
        self.assertNotIn('.0;', content.decode('utf-8-sig'))

    def test_unsplittable_street(self):
        self.partner_hu.street = "Tanya 152"
        _title, rows = self._read_xlsx(self._generate(self._create_picking(self.partner_hu)))
        row = dict(zip(MPL_DOMESTIC_HEADER, rows[1]))
        self.assertEqual(row['Címzett közelebbi cím'], "Tanya 152")
        self.assertEqual(row['Címzett közterület név'], '')

    def test_international_with_customs(self):
        self.carrier.write({'mpl_basic_service': 'A_13_EMS', 'mpl_delivery_mode': 'HA'})
        pickings = self._create_picking(self.partner_de) | self._create_picking(self.partner_ch)
        _title, rows = self._read_xlsx(self._generate(pickings))
        self.assertEqual(rows[0], MPL_INTERNATIONAL_HEADER)
        rows = [dict(zip(MPL_INTERNATIONAL_HEADER, row)) for row in rows[1:]]
        # Germany needs no customs line, Switzerland has one product line with the parcel number
        self.assertEqual([row['Sorszám'] for row in rows], [1, 2, 2])
        self.assertEqual(rows[0]['Ország'], 'DE')
        self.assertEqual(rows[0]['Címzett irányítószám'], 10115)
        self.assertEqual(rows[0]['Feladó cégnév'], "MPL Test Kft.")
        self.assertEqual(rows[0]['EMS tipus'], 'PACK')
        self.assertEqual(rows[1]['Valutanem'], 'HUF')
        self.assertEqual(rows[1]['Küldeményfajta kód'], 11)
        self.assertEqual(rows[1]['Küldeménytartalom'], "Herbal tea")
        self.assertEqual(rows[0]['Küldeményfajta kód'], '')
        self.assertEqual(rows[2]['Vámáru megnevezés'], "Herbal tea")
        self.assertEqual(rows[2]['Vámáru mennyiség'], 4)
        self.assertEqual(rows[2]['Vámáru Érték'], 8000)
        self.assertEqual(rows[2]['Vámáru mennnyiségi egység'], 'db')
        self.assertEqual(rows[2]['Vámtarifa kód'], '09021000')
        self.assertEqual(rows[2]['Vámáru tömeg'], 2000)
        self.assertEqual(rows[2]['Címzett név'], '')

    def test_errors(self):
        with self.assertRaises(UserError):
            self._generate(self.env['stock.picking'])
        domestic = self._create_picking(self.partner_hu)
        international_carrier = self.carrier.copy({'mpl_basic_service': 'A_125_HAR'})
        international = self._create_picking(self.partner_de, carrier=international_carrier)
        with self.assertRaisesRegex(UserError, "separate import files"):
            self._generate(domestic | international)
