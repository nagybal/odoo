import io
import re

import xlsxwriter

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.binary import BinaryBytes

from odoo.addons.delivery_mpl.models.delivery_carrier import MPL_DOMESTIC_SERVICES

# Headers of the import files of the MPL web address label filler (webcik.posta.hu), copied
# from the sample files of Magyar Posta. They must match character by character, typos included.
MPL_DOMESTIC_HEADER = [
    'Sorszám', 'Megállapodás', 'Várható feladás dátuma', 'Feladó partnerkód', 'Feladó név',
    'Feladó email', 'Feladó telefon', 'Feladó irányítószám', 'Feladó település', 'Feladó közelebbi cím',
    'Feladó közterület név', 'Feladó közterület jelleg', 'Feladó házszám', 'Feladó számlaszám',
    'Feladás helye', 'Címzett partnerkód', 'Címzett név', 'Címzett email', 'Címzett telefon',
    'Címzett irányítószám', 'Címzett település', 'Címzett közelebbi cím', 'Címzett közterület név',
    'Címzett közterület jelleg', 'Címzett házszám', 'Megjegyzés', 'Ügyféladat 1', 'Ügyféladat 2',
    'Alapszolgáltatás', 'Tömeg', 'Szolgaltatások', 'Értéknyilvánítás', 'Árufizetés', 'Méret kód',
    'Szélesség', 'Magasság', 'Mélység', 'Szállítás módja', 'Kézbesítő hely', 'Fix kézbesítési nap',
    'Hulladék', 'Időablak', 'Őrzési idő',
]
MPL_INTERNATIONAL_HEADER = [
    'Sorszám', 'Megállapodás', 'Várható feladás dátuma', 'Feladó partnerkód', 'Feladó név',
    'Feladó cégnév', 'Feladó email', 'Feladó telefon', 'Feladó irányítószám', 'Feladó település',
    'Feladó közelebbi cím', 'Feladó közterület név', 'Feladó közterület jelleg', 'Feladó házszám',
    'Feladás helye', 'Címzett partnerkód', 'Címzett név', 'Címzett cégnév', 'Címzett email',
    'Címzett telefon', 'Megjegyzés', 'Ügyféladat 1', 'Ügyféladat 2', 'Ország', 'Címzett irányítószám',
    'Címzett település', 'Címzett közelebbi cím', 'Kézbesítő hely', 'Alapszolgáltatás',
    'Küldeményfajta kód', 'Küldeménytartalom', 'Kézbesítés módja', 'Tömeg', 'Értéknyilvánítás',
    'Árufizetés', 'Szolgaltatások', 'Valutanem', 'Export engedélyszám', 'EMS tipus',
    'Vámáru megnevezés', 'Vámáru mennyiség', 'Vámáru mennnyiségi egység', 'Vámáru Érték',
    'Vámtarifa kód', 'Származási ország', 'Vámáru tömeg', 'Dokumentum azonosító',
    'Dokumentum megnevezés',
]
MPL_SHEET_NAME = 'Alapértelmezett import szerkeze'
MPL_MAX_ROWS = 500

# Types of public spaces (közterület jelleg) used to split a Hungarian street into its parts
STREET_TYPES = (
    'utca', 'út', 'útja', 'tér', 'tere', 'köz', 'körút', 'körtér', 'sor', 'sétány', 'park', 'dűlő',
    'fasor', 'liget', 'lejtő', 'lépcső', 'rakpart', 'sugárút', 'telep', 'udvar', 'kert', 'árok', 'part',
    'ösvény', 'zug', 'major', 'tanya', 'lakótelep', 'lakópark', 'hegy', 'domb', 'sziget', 'kapu',
)
STREET_RE = re.compile(r'^(?P<name>.+?)\s+(?P<type>%s)\.?\s+(?P<number>\S.*)$' % '|'.join(STREET_TYPES), re.IGNORECASE)


class MplImportFile(models.TransientModel):
    _name = 'mpl.import.file'
    _description = "MPL Import File"

    picking_ids = fields.Many2many('stock.picking', string="Deliveries")
    file_format = fields.Selection([('xlsx', "Excel (xlsx)"), ('csv', "CSV")], default='xlsx', required=True)
    file_data = fields.Binary(readonly=True, attachment=False)
    file_name = fields.Char(readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'picking_ids' in fields_list and self.env.context.get('active_model') == 'stock.picking':
            res['picking_ids'] = [fields.Command.set(self.env.context.get('active_ids', []))]
        return res

    def action_generate(self):
        self.ensure_one()
        pickings = self.picking_ids
        if not pickings:
            raise UserError(self.env._("Select at least one delivery."))
        wrong_carrier = pickings.filtered(lambda p: p.carrier_id.delivery_type != 'mpl')
        if wrong_carrier:
            raise UserError(self.env._(
                "These deliveries are not shipped with an MPL delivery method: %s",
                ", ".join(wrong_carrier.mapped('name'))))
        domestic = pickings.filtered(lambda p: p.carrier_id.mpl_basic_service in MPL_DOMESTIC_SERVICES)
        if domestic and domestic != pickings:
            raise UserError(self.env._(
                "MPL takes domestic and international parcels in separate import files. "
                "Select only domestic or only international deliveries."))
        header, rows = self._get_rows(pickings, international=not domestic)
        if len(rows) > MPL_MAX_ROWS:
            raise UserError(self.env._("An MPL import file holds at most %s lines.", MPL_MAX_ROWS))
        content = self._write_xlsx(header, rows) if self.file_format == 'xlsx' else self._write_csv(header, rows)
        file_name = 'mpl_import_%s_%s.%s' % (
            'belfold' if domestic else 'nemzetkozi',
            fields.Date.to_string(fields.Date.context_today(self)),
            self.file_format,
        )
        self.write({
            'file_data': BinaryBytes(content, filename=file_name),
            'file_name': file_name,
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s/%s/file_data/%s?download=true' % (self._name, self.id, file_name),
            'target': 'self',
        }

    # ----------------------------------------------------------------
    # Rows
    # ----------------------------------------------------------------

    @api.model
    def _split_street(self, street):
        """ Split a Hungarian street into its name, its type and the house number,
        or return False if it cannot be split. """
        match = STREET_RE.match((street or '').strip())
        if not match:
            return False
        return match['name'], match['type'].lower(), match['number']

    @api.model
    def _format_phone(self, phone):
        """ Phone number as the MPL samples write it (+3630-1234567), at most 13 characters. """
        if not phone:
            return ''
        digits = re.sub(r'[^\d+]', '', phone)
        if digits.startswith('06'):
            digits = '+36' + digits[2:]
        mobile = re.match(r'^\+36(20|30|31|50|70)(\d{7})$', digits)
        if mobile:
            return '+36%s-%s' % (mobile[1], mobile[2])
        return digits[:13]

    @api.model
    def _number(self, value):
        """ Write digit-only values as numbers, as in the MPL samples, unless they start with a zero. """
        value = (value or '').replace(' ', '')
        return int(value) if value.isdigit() and not value.startswith('0') else value

    @api.model
    def _amount(self, value):
        """ Write whole amounts without decimals (7960, not 7960.0), as in the MPL samples. """
        return int(value) if float(value).is_integer() else value

    def _get_sender_values(self, picking, carrier):
        company = picking.company_id
        sender = picking.picking_type_id.warehouse_id.partner_id or company.partner_id
        street = ' '.join(filter(None, [sender.street, sender.street2]))
        parts = self._split_street(sender.street) if not sender.street2 else False
        return {
            'Megállapodás': self._number(carrier.mpl_agreement_code),
            'Feladó email': sender.email or company.email or '',
            'Feladó telefon': self._format_phone(sender.phone or company.phone),
            'Feladó irányítószám': self._number(sender.zip),
            'Feladó település': sender.city or '',
            'Feladó közelebbi cím': '' if parts else street,
            'Feladó közterület név': parts[0] if parts else '',
            'Feladó közterület jelleg': parts[1] if parts else '',
            'Feladó házszám': parts[2] if parts else '',
        }

    def _get_services(self, picking, carrier, packages):
        domestic = carrier.mpl_basic_service in MPL_DOMESTIC_SERVICES
        services = []
        if domestic:
            services.append('K_ORZ')
            if any(carrier._mpl_is_bulky(package.dimension) for package in packages):
                services.append('K_TER')
            if carrier.mpl_fragile:
                services.append('K_TOR')
            if carrier.mpl_time_guarantee and carrier.mpl_basic_service == 'A_175_UZL':
                services.append('K_IDO')
        cod_amount = carrier._mpl_get_cod_amount(picking)
        if cod_amount:
            services.append('K_UVT')
        insured_value = carrier._mpl_get_insured_value(picking)
        if insured_value:
            services.append('K_ENY')
        return services, cod_amount, insured_value

    def _get_rows(self, pickings, international):
        header = MPL_INTERNATIONAL_HEADER if international else MPL_DOMESTIC_HEADER
        rows = []
        for sequence, picking in enumerate(pickings, start=1):
            carrier = picking.carrier_id
            partner = picking.partner_id
            commercial = partner.commercial_partner_id
            packages = carrier._mpl_get_packages(picking)
            weight = sum(package.weight for package in packages)
            services, cod_amount, insured_value = self._get_services(picking, carrier, packages)
            values = {
                'Sorszám': sequence,
                **self._get_sender_values(picking, carrier),
                'Címzett email': partner.email or '',
                'Címzett telefon': self._format_phone(partner.phone),
                'Címzett irányítószám': self._number(partner.zip),
                'Címzett település': partner.city or '',
                'Ügyféladat 1': (picking.sale_id.name or picking.origin or '')[:40],
                'Ügyféladat 2': picking.name[:40],
                'Alapszolgáltatás': carrier.mpl_basic_service,
                'Tömeg': carrier._mpl_to_grams(weight),
                'Szolgaltatások': ','.join(services),
                'Értéknyilvánítás': insured_value or '',
                'Árufizetés': cod_amount or '',
            }
            street = ' '.join(filter(None, [partner.street, partner.street2]))
            if international:
                values.update({
                    'Feladó név': self.env.user.name,
                    'Feladó cégnév': picking.company_id.name,
                    'Címzett név': partner.name or commercial.name,
                    'Címzett cégnév': commercial.name if commercial != partner and commercial.is_company else '',
                    'Ország': partner.country_id.code or '',
                    'Címzett közelebbi cím': street[:64],
                    'Kézbesítés módja': 'HA',
                    'EMS tipus': carrier.mpl_ems_type if carrier.mpl_basic_service == 'A_13_EMS' else '',
                })
                customs_rows = self._get_customs_rows(picking, carrier, sequence)
                if customs_rows:
                    values.update({
                        'Valutanem': picking.company_id.currency_id.name,
                        'Küldeményfajta kód': int(carrier.mpl_produce_content),
                        'Küldeménytartalom': ', '.join(row['Vámáru megnevezés'] for row in customs_rows)[:100],
                    })
                rows.append([values.get(column, '') for column in header])
                rows.extend([row.get(column, '') for column in header] for row in customs_rows)
            else:
                parts = self._split_street(partner.street) if not partner.street2 else False
                delivery_mode = carrier.mpl_delivery_mode
                values.update({
                    'Feladó név': picking.company_id.name,
                    'Címzett név': partner.name or commercial.name,
                    'Címzett közelebbi cím': '' if parts else street[:64],
                    'Címzett közterület név': parts[0] if parts else '',
                    'Címzett közterület jelleg': parts[1] if parts else '',
                    'Címzett házszám': parts[2] if parts else '',
                    'Méret kód': picking.mpl_parcel_size or '' if delivery_mode == 'CS' else '',
                    'Szállítás módja': delivery_mode,
                    'Kézbesítő hely': picking.mpl_pickup_point_id.name or '' if delivery_mode != 'HA' else '',
                    'Őrzési idő': int(carrier.mpl_retention),
                })
                rows.append([values.get(column, '') for column in header])
        return header, rows

    def _get_customs_rows(self, picking, carrier, sequence):
        """ Customs lines of a parcel sent outside the European Union: one line per product,
        with the sequence number of the parcel. """
        if picking.partner_id.country_id in self.env.ref('base.europe').country_ids:
            return []
        rows = []
        for commodity in carrier._get_commodities_from_stock_move_lines(picking.move_line_ids):
            product = commodity.product_id
            if not product.hs_code:
                raise UserError(self.env._("Set the HS code of the product %s.", product.display_name))
            rows.append({
                'Sorszám': sequence,
                'Vámáru megnevezés': product.name[:100],
                'Vámáru mennyiség': int(commodity.qty),
                'Vámáru mennnyiségi egység': 'db',
                'Vámáru Érték': self._amount(picking.company_id.currency_id.round(commodity.monetary_value * commodity.qty)),
                'Vámtarifa kód': self._number(product.hs_code),
                'Származási ország': commodity.country_of_origin or 'HU',
                'Vámáru tömeg': carrier._mpl_to_grams(product.weight * commodity.real_qty),
            })
        return rows

    # ----------------------------------------------------------------
    # Files
    # ----------------------------------------------------------------

    @api.model
    def _write_xlsx(self, header, rows):
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet(MPL_SHEET_NAME)
        for row_index, row in enumerate([header, *rows]):
            for col_index, value in enumerate(row):
                # Empty strings are not written: the cells stay blank, as in the MPL samples
                sheet.write(row_index, col_index, value)
        workbook.close()
        return output.getvalue()

    @api.model
    def _write_csv(self, header, rows):
        """ CSV as in the MPL samples: UTF-8 with a byte order mark, semicolons, CRLF line ends. """
        lines = [';'.join(str(value).replace(';', ',') for value in row) for row in [header, *rows]]
        return ('\ufeff' + '\r\n'.join(lines) + '\r\n').encode('utf-8')
