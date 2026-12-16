import json
import logging
import uuid

import requests
from werkzeug.urls import url_join

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

TIMEOUT = 30

MPL_URLS = {
    'test': 'https://sandbox.api.posta.hu/',
    'prod': 'https://core.api.posta.hu/',
}


class MplRequest:
    """ Client of the MPL API (https://devportal.posta.hu). """

    def __init__(self, carrier):
        self.carrier = carrier
        self.env = carrier.env
        self.base_url = MPL_URLS['prod' if carrier.prod_environment else 'test']
        self._token = None

    # ----------------------------------------------------------------
    # Low level
    # ----------------------------------------------------------------

    def _get_token(self):
        if self._token:
            return self._token
        carrier = self.carrier.sudo()
        if not carrier.mpl_api_key or not carrier.mpl_api_secret:
            raise UserError(self.env._("Set the MPL API key and secret on the delivery method %s.", carrier.name))
        try:
            response = requests.post(
                url_join(self.base_url, 'oauth2/token'),
                auth=(carrier.mpl_api_key, carrier.mpl_api_secret),
                data={'grant_type': 'client_credentials'},
                timeout=TIMEOUT,
            )
        except requests.exceptions.RequestException as e:
            _logger.warning("MPL authentication failed: %s", e)
            raise UserError(self.env._("Could not connect to the MPL API. Please try again later.")) from e
        if response.status_code != 200:
            raise UserError(self.env._(
                "The MPL API rejected the API key and secret of the delivery method %(carrier)s (HTTP %(status)s).",
                carrier=carrier.name, status=response.status_code,
            ))
        self._token = response.json()['access_token']
        return self._token

    def _request(self, method, path, json_data=None, params=None):
        carrier = self.carrier.sudo()
        if not carrier.mpl_accounting_code:
            raise UserError(self.env._("Set the MPL customer code on the delivery method %s.", carrier.name))
        headers = {
            'Authorization': 'Bearer %s' % self._get_token(),
            'X-Accounting-Code': carrier.mpl_accounting_code,
            'X-Request-ID': str(uuid.uuid4()),
            'Accept': 'application/json',
        }
        url = url_join(self.base_url, 'v2/mplapi/' + path)
        self.carrier.log_xml("%s %s\n%s" % (method, url, json.dumps(json_data or params or {}, indent=2)), path)
        try:
            response = requests.request(method, url, headers=headers, json=json_data, params=params, timeout=TIMEOUT)
        except requests.exceptions.RequestException as e:
            _logger.warning("MPL request %s %s failed: %s", method, path, e)
            raise UserError(self.env._("Could not connect to the MPL API. Please try again later.")) from e
        self.carrier.log_xml(response.text, path + '_response')
        try:
            result = response.json() if response.content else {}
        except ValueError:
            result = {}
        if response.status_code >= 400:
            raise UserError(self._format_errors(result) or self.env._(
                "The MPL API returned an error (HTTP %s).", response.status_code))
        return result

    def _format_errors(self, result):
        """ Return the error messages of an MPL API result, or of a list of results. """
        results = result if isinstance(result, list) else [result]
        messages = []
        for res in results:
            if not isinstance(res, dict):
                continue
            text_key = 'text' if (self.env.lang or '').startswith('hu') else 'text_eng'
            for error in res.get('errors') or []:
                text = error.get(text_key) or error.get('text') or error.get('text_eng') or ''
                messages.append("%s: %s" % (error.get('code', ''), text))
            if res.get('message') and not res.get('errors'):
                messages.append(res['message'])
        return "\n".join(messages)

    # ----------------------------------------------------------------
    # Operations
    # ----------------------------------------------------------------

    def create_shipments(self, shipments):
        """ POST /shipments: create the shipments and return their results, in the same order. """
        results = self._request('POST', 'shipments', json_data=shipments)
        errors = self._format_errors(results)
        if errors:
            raise UserError(self.env._("MPL could not create the shipment:\n%s", errors))
        return results

    def delete_shipment(self, tracking_number):
        """ DELETE /shipments/{trackingNumber} """
        results = self._request('DELETE', 'shipments/%s' % tracking_number)
        errors = self._format_errors(results)
        if errors:
            raise UserError(self.env._("MPL could not cancel the shipment %(ref)s:\n%(errors)s", ref=tracking_number, errors=errors))
        return results

    def close_shipments(self, tracking_numbers):
        """ POST /shipments/close: close the dispatch list of the given parcels. """
        results = self._request('POST', 'shipments/close', json_data={
            'trackingNumbers': tracking_numbers,
            'checkList': True,
            'checkListWithPrice': True,
        })
        errors = self._format_errors(results)
        if errors:
            raise UserError(self.env._("MPL could not close the dispatch list:\n%s", errors))
        return results[0] if isinstance(results, list) and results else results

    def get_delivery_places(self, postcode, service_point_types):
        """ POST /deliveryplace: pickup points around a postcode. """
        return self._request('POST', 'deliveryplace', json_data={
            'deliveryplacesQuery': {'postCode': postcode},
            'servicePointType': service_point_types,
        })
