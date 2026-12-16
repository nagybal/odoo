import base64
import re

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round

from .mpl_price_list import MPL_LIST_PRICES, MPL_PRICE_ZONES
from .mpl_request import MplRequest

MPL_DOMESTIC_SERVICES = ('A_175_UZL', 'A_177_MPC')

MPL_BASIC_SERVICES = [
    ('A_175_UZL', "MPL Business Parcel"),
    ('A_177_MPC', "MPL Postal Parcel"),
    ('A_125_HAR', "MPL Europe Standard"),
    ('A_13_EMS', "International EMS"),
    ('A_123_EUP', "Europe+ Parcel"),
    ('A_122_ECS', "International Priority Parcel"),
    ('A_121_CSG', "International Parcel"),
]

MPL_DELIVERY_MODES = [
    ('HA', "Home Delivery"),
    ('PM', "Poste Restante"),
    ('PP', "PostaPont"),
    ('CS', "Parcel Terminal"),
]

MPL_LABEL_TYPES = [
    ('A4', "A4"),
    ('A5', "A5"),
    ('A5inA4', "A5 on A4"),
    ('A5E', "A5E"),
    ('A6', "A6"),
    ('A6inA4', "A6 on A4"),
    ('T_10x10', "10x10 cm (thermal)"),
    ('N_10x10inA4', "10x10 cm on A4"),
]

# Content types of the customs declaration (CN22/CN23), with the codes of MPL
MPL_PRODUCE_CONTENTS = [
    ('11', "Sale of Goods"),
    ('21', "Returned Goods"),
    ('31', "Gift"),
    ('32', "Commercial Sample"),
    ('91', "Documents"),
    ('999', "Other"),
]

# Maximum weight in kg, per basic service and delivery mode (MPL API integration recommendations)
MPL_MAX_WEIGHTS = {
    ('A_175_UZL', 'HA'): 40,
    ('A_175_UZL', 'PM'): 30,
    ('A_175_UZL', 'PP'): 20,
    ('A_175_UZL', 'CS'): 20,
    ('A_177_MPC', 'HA'): 10,
    ('A_177_MPC', 'PM'): 10,
    ('A_125_HAR', 'HA'): 31.5,
}

# Largest parcel terminal sizes, in mm
MPL_PARCEL_TERMINAL_SIZES = [
    ('S', (310, 250, 70)),
    ('M', (500, 310, 160)),
    ('L', (500, 310, 350)),
]

# Surcharges, as a share of the base price of the parcel
MPL_BULKY_SURCHARGE = 1.0
MPL_FRAGILE_SURCHARGE = 0.75


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    delivery_type = fields.Selection(
        selection_add=[('mpl', "MPL (Magyar Posta)")],
        ondelete={'mpl': lambda recs: recs.write({'delivery_type': 'in_house', 'active': False})},
    )
    mpl_api_key = fields.Char(string="MPL API Key", groups='base.group_system')
    mpl_api_secret = fields.Char(string="MPL API Secret", groups='base.group_system')
    mpl_accounting_code = fields.Char(
        string="MPL Customer Code", groups='base.group_system',
        help="Customer code (ügyfélkód) of the MPL contract, sent in each request to the MPL API.")
    mpl_agreement_code = fields.Char(
        string="MPL Agreement Code", size=8,
        help="Agreement code (megállapodáskód) of the MPL contract. Leave it empty without a contract.")
    mpl_basic_service = fields.Selection(MPL_BASIC_SERVICES, string="MPL Service", default='A_175_UZL')
    mpl_delivery_mode = fields.Selection(MPL_DELIVERY_MODES, string="MPL Delivery Mode", default='HA')
    mpl_ems_type = fields.Selection(
        [('PACK', "Goods"), ('PRINT', "Documents")], string="MPL EMS Content", default='PACK')
    mpl_produce_content = fields.Selection(
        MPL_PRODUCE_CONTENTS, string="MPL Customs Content Type", default='11',
        help="Content type of the customs declaration of the parcels sent outside the European Union.")
    mpl_retention = fields.Selection(
        [('0', "0 working days"), ('5', "5 working days"), ('10', "10 working days")],
        string="MPL Retention Time", default='5',
        help="Number of working days MPL keeps the parcel if it cannot be delivered.")
    mpl_fragile = fields.Boolean(
        string="MPL Fragile", help="Handle the parcels as fragile goods (K_TOR). It adds 75% to the base price.")
    mpl_time_guarantee = fields.Boolean(
        string="MPL 1 Working Day Guarantee", help="Deliver the parcels on the next working day (K_IDO).")
    mpl_label_type = fields.Selection(MPL_LABEL_TYPES, string="MPL Label Size", default='A5')
    mpl_label_format = fields.Selection([('PDF', "PDF"), ('ZPL', "ZPL")], string="MPL Label Format", default='PDF')
    mpl_price_zone = fields.Selection(
        [('hu', "Hungary"),
         ('at_de_nl', "Austria, Germany, Netherlands"),
         ('it_es', "Italy, Spain"),
         ('cn_us_hk', "China, USA, Hong Kong")],
        string="MPL Price Zone", default='hu',
        help="Destination countries whose MPL list prices are loaded into the pricing rules.")
    mpl_open_picking_count = fields.Integer(compute='_compute_mpl_open_picking_count')

    @api.constrains('delivery_type', 'mpl_basic_service', 'mpl_delivery_mode')
    def _check_mpl_delivery_mode(self):
        for carrier in self.filtered(lambda c: c.delivery_type == 'mpl'):
            if carrier.mpl_basic_service not in MPL_DOMESTIC_SERVICES and carrier.mpl_delivery_mode != 'HA':
                raise ValidationError(self.env._("International MPL services are delivered to the address only."))
            if carrier.mpl_basic_service == 'A_177_MPC' and carrier.mpl_delivery_mode in ('PP', 'CS'):
                raise ValidationError(self.env._(
                    "MPL Postal Parcels cannot be delivered to a PostaPont or a parcel terminal."))

    def _compute_mpl_open_picking_count(self):
        for carrier in self:
            carrier.mpl_open_picking_count = carrier.delivery_type == 'mpl' and self.env['stock.picking'].search_count(
                carrier._mpl_open_pickings_domain())

    def _compute_supports_cash_on_delivery(self):
        super()._compute_supports_cash_on_delivery()
        for carrier in self.filtered(lambda c: c.delivery_type == 'mpl'):
            carrier.supports_cash_on_delivery = True

    def _compute_supports_shipping_insurance(self):
        super()._compute_supports_shipping_insurance()
        for carrier in self.filtered(lambda c: c.delivery_type == 'mpl'):
            carrier.supports_shipping_insurance = True

    # ----------------------------------------------------------------
    # Prices
    # ----------------------------------------------------------------

    def action_mpl_load_list_prices(self):
        """ Replace the pricing rules by the MPL list prices of the service and the price zone,
        without VAT, in the currency and the weight unit of the company. """
        self.ensure_one()
        key = (self.mpl_basic_service, self.mpl_delivery_mode, self.mpl_price_zone)
        if key not in MPL_LIST_PRICES:
            raise UserError(self.env._(
                "There are no MPL list prices for this service, delivery mode and price zone. "
                "Enter the prices of your contract in the pricing rules."))
        vat_rate, bands = MPL_LIST_PRICES[key]
        company = self.company_id or self.env.company
        huf = self.env.ref('base.HUF')
        kg = self.env.ref('uom.product_uom_kgm')
        weight_uom = self.env['product.template']._get_weight_uom_id_from_ir_config_parameter()
        rules = []
        for sequence, (max_kg, gross_huf) in enumerate(bands, start=1):
            net_price = huf._convert(gross_huf / (1 + vat_rate / 100), company.currency_id, company, fields.Date.today())
            rules.append(Command.create({
                'sequence': sequence,
                'variable': 'weight',
                'operator': '<=',
                'max_value': kg._compute_quantity(max_kg, weight_uom, round=False),
                'list_base_price': company.currency_id.round(net_price),
            }))
        countries = self.env['res.country'].search([('code', 'in', MPL_PRICE_ZONES[self.mpl_price_zone])])
        self.write({
            'price_rule_ids': [Command.clear(), *rules],
            'country_ids': [Command.set(countries.ids)],
        })
        return True

    def _mpl_get_surcharge_rate(self, packages):
        """ Return the share of the base price added for the bulky packages and the fragile handling. """
        rate = MPL_FRAGILE_SURCHARGE if self.mpl_fragile and self.mpl_basic_service in MPL_DOMESTIC_SERVICES else 0.0
        if any(self._mpl_is_bulky(package.dimension) for package in packages):
            rate += MPL_BULKY_SURCHARGE
        return rate

    def _mpl_is_bulky(self, dimension):
        """ Whether a parcel of these dimensions (in the length unit of the company) is bulky (K_TER). """
        if self.mpl_basic_service not in MPL_DOMESTIC_SERVICES:
            return False
        sizes = sorted(self._mpl_to_mm(dimension.get(key) or 0.0) for key in ('length', 'width', 'height'))
        smallest, middle, longest = sizes
        if self.mpl_basic_service == 'A_175_UZL':
            return longest > 1200 or middle > 600 or smallest > 600
        return longest > 1000 or longest + middle + smallest > 1800

    def _mpl_to_mm(self, length):
        length_uom = self.env['product.template']._get_length_uom_id_from_ir_config_parameter()
        return length_uom._compute_quantity(length, self.env.ref('uom.product_uom_millimeter'), round=False)

    def _mpl_check_weight(self, weight):
        """ Return an error message if the weight (in the weight unit of the company) is over the limit. """
        max_kg = MPL_MAX_WEIGHTS.get((self.mpl_basic_service, self.mpl_delivery_mode))
        if not max_kg:
            return False
        weight_uom = self.env['product.template']._get_weight_uom_id_from_ir_config_parameter()
        weight_kg = weight_uom._compute_quantity(weight, self.env.ref('uom.product_uom_kgm'), round=False)
        if weight_kg > max_kg:
            return self.env._(
                "The parcel weighs %(weight)s kg, over the %(max)s kg limit of %(carrier)s.",
                weight=float_round(weight_kg, 3), max=max_kg, carrier=self.name)
        return False

    def _mpl_check_destination(self, partner):
        """ Return an error message if the service does not go to the country of the partner. """
        country = partner.country_id
        if not country:
            return self.env._("Set the country of the address of %s.", partner.display_name)
        domestic = self.mpl_basic_service in MPL_DOMESTIC_SERVICES
        if domestic and country.code != 'HU':
            return self.env._("%(service)s only delivers in Hungary.", service=self._mpl_service_name())
        if not domestic and country.code == 'HU':
            return self.env._("%(service)s only delivers abroad.", service=self._mpl_service_name())
        return False

    def _mpl_service_name(self):
        return dict(self._fields['mpl_basic_service']._description_selection(self.env))[self.mpl_basic_service]

    def mpl_rate_shipment(self, order):
        error = self._mpl_check_destination(order.partner_shipping_id)
        if not error and self._get_price_available(order) is None:
            error = self.env._(
                "No pricing rule of %s matches the order. Load the MPL list prices or add your contract prices.",
                self.name)
        if error:
            return {'success': False, 'price': 0.0, 'error_message': error, 'warning_message': False}
        res = self.in_house_rate_shipment(order)
        if res['success'] and self.mpl_fragile and self.mpl_basic_service in MPL_DOMESTIC_SERVICES:
            res['price'] *= 1 + MPL_FRAGILE_SURCHARGE
        return res

    def _mpl_get_picking_price(self, picking, packages):
        """ Price of the shipment of the picking, in the company currency. """
        weight = sum(package.weight for package in packages)
        volume = sum(move.product_id.volume * move.quantity for move in picking.move_ids)
        total = picking.sale_id._compute_amount_total_without_delivery() if picking.sale_id else 0.0
        if picking.sale_id:
            total = self._compute_currency(picking.sale_id, total, 'pricelist_to_company')
        price = self._get_price_from_picking(total, weight, volume, sum(picking.move_ids.mapped('quantity')))
        if price is None:
            raise UserError(self.env._(
                "No pricing rule of %(carrier)s matches the delivery %(picking)s.",
                carrier=self.name, picking=picking.name))
        return price * (1 + self._mpl_get_surcharge_rate(packages))

    # ----------------------------------------------------------------
    # Shipping
    # ----------------------------------------------------------------

    def _mpl_open_pickings_domain(self):
        return [
            ('carrier_id', '=', self.id),
            ('carrier_tracking_ref', '!=', False),
            ('mpl_dispatch_closed', '=', False),
            ('state', '=', 'done'),
        ]

    def _mpl_get_packages(self, picking):
        default_package_type = self.env['stock.package.type']
        return self._get_packages_from_picking(picking, default_package_type)

    def _mpl_prepare_shipment(self, picking, packages):
        partner = picking.partner_id
        company = picking.company_id
        sender_partner = picking.picking_type_id.warehouse_id.partner_id or company.partner_id
        errors = [
            self._mpl_check_destination(partner),
            *(self._mpl_check_weight(package.weight) for package in packages),
        ]
        service = self.mpl_basic_service
        domestic = service in MPL_DOMESTIC_SERVICES
        max_packages = 16 if service == 'A_175_UZL' and self.mpl_delivery_mode != 'CS' else 1
        if len(packages) > max_packages:
            errors.append(self.env._(
                "%(service)s takes at most %(count)s parcel(s) per shipment, the delivery %(picking)s has %(packages)s.",
                service=self._mpl_service_name(), count=max_packages, picking=picking.name, packages=len(packages)))
        bulky = any(self._mpl_is_bulky(package.dimension) for package in packages)
        if bulky and self.mpl_delivery_mode in ('PP', 'CS'):
            errors.append(self.env._("Bulky parcels cannot be delivered to a PostaPont or a parcel terminal."))
        if self.mpl_delivery_mode in ('PM', 'PP', 'CS') and not picking.mpl_pickup_point_id:
            errors.append(self.env._("Set the MPL pickup point of the delivery %s.", picking.name))
        if self.mpl_delivery_mode == 'CS' and not picking.mpl_parcel_size:
            errors.append(self.env._("Set the parcel terminal size of the delivery %s.", picking.name))
        if not partner.zip or not partner.city or not partner.street:
            errors.append(self.env._("Set the street, the zip code and the city of %s.", partner.display_name))
        customs_needed = not domestic and partner.country_id not in self.env.ref('base.europe').country_ids
        customs = []
        if customs_needed:
            for commodity in self._get_commodities_from_stock_move_lines(picking.move_line_ids):
                product = commodity.product_id
                if not product.hs_code:
                    errors.append(self.env._("Set the HS code of the product %s.", product.display_name))
                    continue
                customs.append({
                    'produceName': product.name[:100],
                    'produceCount': int(commodity.qty),
                    'produceValue': float_round(commodity.monetary_value * commodity.qty, 2),
                    'tariffCode': product.hs_code.replace(' ', '')[:10],
                    'country': commodity.country_of_origin or 'HU',
                    'weightValue': self._mpl_to_grams(product.weight * commodity.real_qty),
                })
        errors = [error for error in errors if error]
        if errors:
            raise UserError("\n".join(errors))

        extra = []
        if domestic:
            extra.append('K_ORZ')
            if bulky:
                extra.append('K_TER')
            if self.mpl_fragile:
                extra.append('K_TOR')
            if self.mpl_time_guarantee and service == 'A_175_UZL':
                extra.append('K_IDO')
        services = {'basic': service, 'deliveryMode': self.mpl_delivery_mode}
        cod_amount = self._mpl_get_cod_amount(picking)
        if cod_amount:
            extra.append('K_UVT')
            services['cod'] = cod_amount
        insured_value = self._mpl_get_insured_value(picking)
        if insured_value:
            extra.append('K_ENY')
            services['value'] = insured_value
        if customs:
            currency = company.currency_id.name
            services.update({
                'customsValue': float_round(sum(c['produceValue'] for c in customs), 2),
                'customsValueCurrency': currency,
                'produceContent': self.mpl_produce_content,
            })
        services['extra'] = extra

        items = []
        for package in packages:
            item = {
                'customData1': (picking.name or '')[:40],
                'weight': {'value': self._mpl_to_grams(package.weight), 'unit': 'G'},
                'services': services,
            }
            if self.mpl_delivery_mode == 'CS':
                item['size'] = picking.mpl_parcel_size
            elif service == 'A_13_EMS':
                item['size'] = self.mpl_ems_type
            if customs:
                item['customs'] = customs
            items.append(item)

        recipient_address = {
            'postCode': partner.zip.replace(' ', '')[:4 if domestic else 10],
            'city': partner.city,
            'address': ' '.join(filter(None, [partner.street, partner.street2]))[:60 if domestic else 64],
        }
        if not domestic:
            recipient_address['countryCode'] = partner.country_id.code
        if self.mpl_delivery_mode in ('PM', 'PP', 'CS'):
            recipient_address['parcelPickupSite'] = picking.mpl_pickup_point_id.name[:60]
        recipient_contact = {
            'name': (partner.name or partner.commercial_partner_id.name)[:150],
            'email': (partner.email or '')[:60] or None,
            'phone': self._mpl_format_phone(partner.phone),
        }
        if partner.commercial_partner_id != partner and partner.commercial_partner_id.is_company:
            recipient_contact['organization'] = partner.commercial_partner_id.name[:120]
        shipment = {
            'developer': 'Odoo',
            'webshopId': picking.name[:100],
            'orderId': (picking.sale_id.name or picking.origin or '')[:50] or None,
            'shipmentDate': fields.Date.to_string(fields.Date.context_today(self)),
            'labelType': self.mpl_label_type,
            'labelFormat': self.mpl_label_format,
            'packageRetention': int(self.mpl_retention),
            'sender': {
                'agreement': self.mpl_agreement_code or '',
                'contact': {
                    'name': company.name[:150],
                    'email': (sender_partner.email or company.email or '')[:60] or None,
                    'phone': self._mpl_format_phone(sender_partner.phone or company.phone),
                },
                'address': {
                    'postCode': (sender_partner.zip or '').replace(' ', '')[:4],
                    'city': sender_partner.city or '',
                    'address': ' '.join(filter(None, [sender_partner.street, sender_partner.street2]))[:60],
                },
            },
            'recipient': {
                'contact': {key: value for key, value in recipient_contact.items() if value},
                'address': recipient_address,
            },
            'item': items,
        }
        if len(items) > 1:
            shipment['groupTogether'] = bool(cod_amount)
        return shipment

    def _mpl_to_grams(self, weight):
        weight_uom = self.env['product.template']._get_weight_uom_id_from_ir_config_parameter()
        grams = weight_uom._compute_quantity(weight, self.env.ref('uom.product_uom_gram'), round=False)
        return max(1, int(float_round(grams, 0)))

    @api.model
    def _mpl_format_phone(self, phone):
        """ MPL accepts phone numbers of at most 14 characters, such as +36301234567. """
        if not phone:
            return None
        phone = re.sub(r'[^\d+]', '', phone)
        if phone.startswith('06'):
            phone = '+36' + phone[2:]
        return phone[:14]

    def _mpl_get_cod_amount(self, picking):
        """ Amount to collect on delivery, in HUF, when the order is paid on delivery. """
        order = picking.sale_id
        if not order or not self.allow_cash_on_delivery:
            return 0
        if not order.transaction_ids._filtered_pending_pay_on_delivery():
            return 0
        huf = self.env.ref('base.HUF')
        return int(float_round(order.currency_id._convert(
            order.amount_total, huf, order.company_id, fields.Date.today()), 0))

    def _mpl_get_insured_value(self, picking):
        """ Declared value of the parcels, in HUF, from the shipping insurance percentage. """
        if not self.shipping_insurance:
            return 0
        value = sum(
            move.product_id.lst_price * move.quantity for move in picking.move_ids
        ) if not picking.sale_id else picking.sale_id._compute_amount_total_without_delivery()
        currency = picking.sale_id.currency_id or picking.company_id.currency_id
        huf = self.env.ref('base.HUF')
        value = currency._convert(value * self.shipping_insurance / 100, huf, picking.company_id, fields.Date.today())
        return int(float_round(value, 0, rounding_method='UP'))

    def mpl_send_shipping(self, pickings):
        mpl = MplRequest(self)
        res = []
        for picking in pickings:
            packages = self._mpl_get_packages(picking)
            shipment = self._mpl_prepare_shipment(picking, packages)
            result = mpl.create_shipments([shipment])[0]
            tracking_numbers = result.get('packageTrackingNumbers') or [result['trackingNumber']]
            tracking_ref = ','.join(tracking_numbers)
            if result.get('label'):
                extension = 'pdf' if self.mpl_label_format == 'PDF' else 'zpl'
                picking.message_post(
                    body=self.env._("MPL label of the shipment %s", tracking_ref),
                    attachments=[(
                        '%s-%s.%s' % (self._get_delivery_label_prefix(), result['trackingNumber'], extension),
                        base64.b64decode(result['label']),
                    )],
                )
            res.append({
                'exact_price': self._mpl_get_picking_price(picking, packages),
                'tracking_number': tracking_ref,
            })
        return res

    def mpl_get_tracking_link(self, picking):
        if not picking.carrier_tracking_ref:
            return False
        return 'https://www.posta.hu/nyomkovetes/nyitooldal?searchvalue=%s' % picking.carrier_tracking_ref.split(',')[0]

    def mpl_cancel_shipment(self, pickings):
        mpl = MplRequest(self)
        for picking in pickings:
            if picking.mpl_dispatch_closed:
                raise UserError(self.env._(
                    "The dispatch list of the delivery %s is closed: MPL cannot cancel it anymore.", picking.name))
            main_tracking_number = picking.carrier_tracking_ref.split(',')[0]
            mpl.delete_shipment(main_tracking_number)
            picking.message_post(body=self.env._("MPL shipment %s cancelled", picking.carrier_tracking_ref))
            picking.carrier_tracking_ref = False

    def action_mpl_close_dispatch(self):
        """ Close the dispatch list of the shipped parcels that are not closed yet,
        and attach the dispatch list to the delivery method. """
        self.ensure_one()
        pickings = self.env['stock.picking'].search(self._mpl_open_pickings_domain())
        if not pickings:
            raise UserError(self.env._("There is no MPL shipment to close."))
        tracking_numbers = [ref for picking in pickings for ref in picking.carrier_tracking_ref.split(',')]
        result = MplRequest(self).close_shipments(tracking_numbers)
        attachments = []
        today = fields.Date.to_string(fields.Date.context_today(self))
        for key, name in (('manifest', 'MPL-dispatch-list'), ('manifestSUM', 'MPL-dispatch-summary'), ('manifestRA', 'MPL-pallet-list')):
            if result.get(key):
                attachments.append(self.env['ir.attachment'].create({
                    'name': '%s-%s.pdf' % (name, today),
                    'raw': base64.b64decode(result[key]),
                    'res_model': self._name,
                    'res_id': self.id,
                    'mimetype': 'application/pdf',
                }))
        prices = {line.get('trackingNumber'): line.get('price') for line in result.get('trackingNrPrices') or []}
        for picking in pickings:
            picking.mpl_dispatch_closed = True
            price = sum(prices.get(ref) or 0.0 for ref in picking.carrier_tracking_ref.split(','))
            body = self.env._("MPL dispatch list closed.")
            if price:
                body += " " + self.env._("MPL price: %s HUF", price)
            picking.message_post(body=body)
        if attachments:
            return {
                'type': 'ir.actions.act_url',
                'url': '/web/content/%s?download=true' % attachments[0].id,
                'target': 'self',
            }
        return True
