# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import re
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.payment_blokbay_donation.models import donation_form as F


class FakeResponse:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


def fake_api(calls):
    def call(method, url, json=None, headers=None, **kw):
        calls.append((method, url, json, headers))
        if method == 'POST':
            return FakeResponse(201, {'id': 'gp_don%06d' % len(calls), 'url': 'https://blokbay.com/pay/gp_don%06d' % len(calls), 'status': 'pending'})
        pid = url.rsplit('/', 1)[1]
        post = next(c[2] for c in calls if c[0] == 'POST')
        return FakeResponse(200, {'id': pid, 'reference': post['reference'], 'amount': post['amount'], 'currency': post['currency'],
                                  'status': 'paid', 'coin': 'USDT', 'network': 'Ethereum', 'tx': '0x' + 'ef' * 32})
    return call


@tagged('post_install', '-at_install', 'blokbay', 'blokbay_extra')
class TestCryptoDonation(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.ref('base.USD').active = True
        cls.provider = cls.env.ref('payment_blokbay.payment_provider_blokbay')
        cls.provider.write({'blokbay_public_key': 'pk_live_abc123def456', 'blokbay_secret_key': 'sk_live_' + 'a1' * 24,
                            'blokbay_webhook_secret': 'whsec_' + 'k' * 40, 'blokbay_api_url': 'https://api.test', 'state': 'enabled',
                            'company_id': cls.env.company.id})
        cls.campaign = cls.env['blokbay.donation.campaign'].create({
            'name': 'School fund', 'slug': 'school-fund', 'currency_id': cls.env.ref('base.USD').id, 'suggested': '10, 25, 50',
            'min_amount': 5, 'max_amount': 500, 'purposes': 'Books\nTeachers', 'is_published': True,
        })

    def test_form_checks(self):
        data = self.campaign._data()
        self.assertEqual((data['suggested'], data['min'], data['max'], data['purposes']), ([1000, 2500, 5000], 500, 50000, ['Books', 'Teachers']))
        ok = {'amount_choice': '25.00', 'purpose': 'Books', 'name': 'Ann', 'email': 'ann@example.com'}
        values, errors = F.validate(data, ok)
        self.assertEqual((errors, values['amount_minor']), ([], 2500))
        for bad in ({'amount_choice': '24.00'}, {'amount_choice': 'custom', 'amount_custom': '4.99'}, {'amount_choice': 'custom', 'amount_custom': '501'},
                    {'amount_choice': 'custom', 'amount_custom': '10.001'}, {'amount_choice': 'custom', 'amount_custom': '-10'},
                    {'purpose': 'Something else'}, {'email': 'nope'}, {'website': 'http://spam'}, {'message': 'see https://x.y'}):
            values, errors = F.validate(data, dict(ok, **bad))
            self.assertTrue(errors, bad)
        values, errors = F.validate(data, dict(ok, amount_choice='custom', amount_custom='12,5'))
        self.assertEqual((errors, values['amount_minor']), ([], 1250))
        self.assertEqual(F.parse_minor('1500', 0), 1500)
        self.assertIsNone(F.parse_minor('1500.5', 0))

    def test_page_tamper_and_paid(self):
        page = self.url_open('/crypto-donation/school-fund')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Donate in crypto', page.text)
        self.assertIn('25.00', page.text)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        Donation = self.env['blokbay.donation']
        # amount not offered by the page: refused on the server, no donation, no payment
        calls = []
        with patch('requests.request', side_effect=fake_api(calls)):
            res = self.url_open('/crypto-donation/school-fund/donate', data={'csrf_token': csrf, 'amount_choice': '0.50', 'purpose': 'Books', 'name': 'Eve', 'email': 'eve@example.com'}, allow_redirects=False)
        self.assertEqual(res.status_code, 200)
        self.assertIn('Check the highlighted fields', res.text)
        self.assertFalse(calls)
        self.assertFalse(Donation.search([('email', '=', 'eve@example.com')]))
        # without the CSRF token: refused by Odoo
        res = self.url_open('/crypto-donation/school-fund/donate', data={'amount_choice': '25.00', 'purpose': 'Books', 'name': 'Eve', 'email': 'eve@example.com'}, allow_redirects=False)
        self.assertNotEqual(res.status_code, 303)
        # valid donation: redirect to the Blokbay page with the amount of the server
        with patch('requests.request', side_effect=fake_api(calls)):
            res = self.url_open('/crypto-donation/school-fund/donate', data={'csrf_token': csrf, 'amount_choice': 'custom', 'amount_custom': '42', 'purpose': 'Teachers', 'name': 'Ann Donor', 'email': 'ann@example.com', 'message': 'Good luck'}, allow_redirects=False)
        self.assertIn(res.status_code, (302, 303))
        self.assertTrue(res.headers['Location'].startswith('https://blokbay.com/pay/gp_don'))
        self.assertEqual((calls[0][2]['amount'], calls[0][2]['currency']), ('42.00', 'USD'))
        donation = Donation.search([('email', '=', 'ann@example.com')])
        self.assertEqual((donation.state, donation.amount, donation.purpose, donation.partner_id.email), ('draft', 42.0, 'Teachers', 'ann@example.com'))
        thanks = self.url_open('/crypto-donation/thanks/%s?token=%s' % (donation.id, donation.access_token))
        self.assertIn('Waiting for your payment', thanks.text)
        self.assertEqual(self.url_open('/crypto-donation/thanks/%s?token=wrong' % donation.id).status_code, 404)
        with patch('requests.request', side_effect=fake_api(calls)):
            donation.transaction_id._handle_notification_data('blokbay', {'reference': donation.transaction_id.reference})
        self.assertEqual((donation.state, donation.coin), ('paid', 'USDT'))
        mail = self.env['mail.mail'].search([('email_to', '=', 'ann@example.com')])
        self.assertTrue(mail)
        thanks = self.url_open('/crypto-donation/thanks/%s?token=%s' % (donation.id, donation.access_token))
        self.assertIn('Thank you, Ann Donor', thanks.text)

    def test_unpublished_hidden(self):
        self.campaign.is_published = False
        self.assertEqual(self.url_open('/crypto-donation/school-fund').status_code, 404)

    def test_status_panel_and_coin_note(self):
        """ The status of the account is shown (no key, no connection of its own) and the coins follow the Blokbay account. """
        self.provider.write({'state': 'disabled', 'blokbay_secret_key': False})
        html = self.campaign.blokbay_status_html
        self.assertIn('id="blokbay-connect-shared"', html)
        self.assertNotIn('id="blokbay-status"', html)
        self.assertNotIn('blokbay-connect-button', html)
        action = self.campaign.action_blokbay_open_provider()
        self.assertEqual((action['res_model'], action['res_id']), ('payment.provider', self.provider.id))
        self.provider.blokbay_coins = '["USDC", "USDT", "ETH"]'
        self.assertIn('USDT, USDC, ETH, from your wallet', self.campaign._coin_note())
        self.provider.blokbay_coins = '[]'
        self.assertIn('USDT, USDC, ETH, BTC or SOL', self.campaign._coin_note())
