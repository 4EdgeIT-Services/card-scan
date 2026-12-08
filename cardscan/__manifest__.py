{
    'name': 'CardScan: Business Card Scanner',
    'version': '20.0.1.0.0',
    'category': 'Sales/CRM',
    'summary': 'Scan visiting cards with AI, research the company and create leads or contacts',
    'description': """
Photograph a business card (front and back), let AI read the details,
research the person and company on the web, classify the industry and
seniority, then create a CRM lead and/or contact with one click.
""",
    'author': 'CardScan',
    'license': 'OPL-1',
    'depends': ['crm', 'mail'],
    'data': [
        'security/ir.access.csv',
        'data/cardscan_designation_level_data.xml',
        'views/cardscan_scan_views.xml',
        'views/cardscan_designation_level_views.xml',
        'views/res_config_settings_views.xml',
        'views/cardscan_menus.xml',
    ],
    'external_dependencies': {'python': ['requests']},
    'installable': True,
    'application': False,
}
