{
    'name': "MPL (Magyar Posta) Shipping",
    'category': 'Shipping Connectors',
    'summary': "Compute MPL shipping rates, ship parcels with Magyar Posta and export MPL import files",
    'description': """
MPL (Magyar Posta) shipping connector
=====================================

* Compute shipping rates from the MPL list prices loaded into the pricing rules,
  with the bulky and fragile surcharges and the weight limits of the services.
* Send domestic and international parcels to the MPL API, print their labels,
  track and cancel them, and close the daily dispatch list.
* Keep the list of the post offices, PostaPonts and parcel terminals of Magyar Posta
  up to date from its public Partner Extra data service, to choose the pickup point
  of the deliveries.
* Export the selected deliveries in the import format of the MPL web address
  label filler, for senders without an MPL API contract.

Using the MPL API needs a postal contract with Magyar Posta.
    """,
    'version': '1.0',
    'depends': ['stock_delivery'],
    'data': [
        'security/ir.access.csv',
        'data/ir_cron_data.xml',
        'views/delivery_carrier_views.xml',
        'views/stock_picking_views.xml',
        'views/mpl_pickup_point_views.xml',
        'wizard/mpl_import_file_views.xml',
    ],
    'author': 'Odoo S.A.',
    'license': 'LGPL-3',
}
