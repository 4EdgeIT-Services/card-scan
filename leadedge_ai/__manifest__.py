{
    'name': 'LeadEdge AI',
    'version': '20.0.1.1.0',
    'category': 'Sales/CRM',
    'summary': 'Scan business / visiting cards with AI OCR, research the company '
               'and create CRM leads or contacts in one click',
    'description': """
Photograph a business card (front and back), let AI read the details,
research the person and company on the web, classify the industry and
seniority, then create a CRM lead and/or contact with one click.
Back from a trade show? Upload the whole stack at once: the cards are
processed in the background and you are notified when they are ready.
""",
    'author': '4Edge IT Solutions',
    'website': 'https://www.4edgeit.com',
    'support': 'support@4edgeit.com',
    'maintainer': '4Edge IT Solutions',
    'license': 'OPL-1',
    # Paid app: uncomment and set your price. Leave commented for a free app.
    # 'price': 49.00,
    # 'currency': 'EUR',
    'depends': ['crm', 'mail'],
    'data': [
        'security/ir.access.csv',
        'data/leadedge_ai_designation_level_data.xml',
        'data/ir_cron.xml',
        'views/leadedge_ai_batch_views.xml',
        'views/leadedge_ai_scan_views.xml',
        'views/leadedge_ai_designation_level_views.xml',
        'views/res_config_settings_views.xml',
        'views/leadedge_ai_menus.xml',
    ],
    'images': ['static/description/banner.png'],
    'external_dependencies': {'python': ['requests']},
    'installable': True,
    'application': True,
    'auto_install': False,
}
