# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
{
    'name': "Crypto Donations",
    'version': '17.0.1.1.0',
    'category': 'Website/Website',
    'summary': "Blokbay crypto donations (USDT, USDC, BTC): donate page for your website with suggested amounts, custom amount with limits, purposes, thank-you page and email, donation list. Funds go straight to your wallet.",
    'description': " ",
    'author': "Blokbay",
    'website': "https://blokbay.com",
    'support': "mail@blokbay.com",
    'depends': ['payment_blokbay', 'website'],
    'data': [
        'security/ir.model.access.csv',
        'views/views.xml',
        'views/templates.xml',
        'data/data.xml',
    ],
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
