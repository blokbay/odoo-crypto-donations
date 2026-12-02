# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import hashlib
import re
import secrets

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.payment_blokbay import const

from . import blokbay_status
from . import donation_form as F


class BlokbayDonationCampaign(models.Model):
    _name = 'blokbay.donation.campaign'
    _description = "Crypto Donation Page"
    _order = 'sequence, id'

    name = fields.Char(string="Title", required=True, translate=True)
    slug = fields.Char(string="Address", required=True, copy=False, help="The page is /crypto-donation/<address>.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    is_published = fields.Boolean(string="Published", default=False, copy=False)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    description = fields.Text(translate=True)
    currency_id = fields.Many2one('res.currency', required=True, default=lambda self: self.env.company.currency_id,
                                  domain=[('name', 'in', const.SUPPORTED_CURRENCIES)])
    suggested = fields.Char(string="Suggested Amounts", default='10, 25, 50, 100', help="Separated by commas; decimals with a dot.")
    allow_custom = fields.Boolean(string="Custom Amount", default=True)
    min_amount = fields.Float(string="Minimum", default=1.0)
    max_amount = fields.Float(string="Maximum", default=10000.0)
    purposes = fields.Text(string="Purposes", translate=True, help="One per line. The donor chooses one; empty = no choice.")
    thanks_message = fields.Text(string="Thank-you Message", translate=True,
                                 default=lambda self: _("Thank you for your donation. It goes straight to our wallet and helps our work."))
    send_thanks_email = fields.Boolean(string="Thank-you Email", default=True)
    donation_ids = fields.One2many('blokbay.donation', 'campaign_id')
    total_paid = fields.Monetary(compute='_compute_totals', currency_field='currency_id')
    count_paid = fields.Integer(compute='_compute_totals', string="Donations")
    url = fields.Char(compute='_compute_url', string="Page")
    blokbay_status_html = fields.Html(string="Status", compute='_compute_blokbay_status', sanitize=False, groups='website.group_website_designer,base.group_system')

    _sql_constraints = [('slug_uniq', 'unique(slug)', "This address is already used by another donation page.")]

    @api.depends_context('uid', 'lang', 'company')
    def _compute_blokbay_status(self):
        html = blokbay_status.status_html(self.env) if self.env.user.has_group('website.group_website_designer') or self.env.is_superuser() else False
        for campaign in self:
            campaign.blokbay_status_html = html

    def action_blokbay_open_provider(self):
        return blokbay_status.open_provider(self.env)

    def _coin_note(self):
        return blokbay_status.only_my_coins(self.env, _("USDT, USDC, ETH, BTC or SOL, from your wallet or an exchange. The donation goes straight to our wallet."))

    def _compute_totals(self):
        for c in self:
            paid = c.donation_ids.filtered(lambda d: d.state == 'paid')
            c.total_paid = sum(paid.mapped('amount'))
            c.count_paid = len(paid)

    @api.depends('slug')
    def _compute_url(self):
        for c in self:
            c.url = '%s/crypto-donation/%s' % (c.get_base_url().rstrip('/'), c.slug) if c.slug else False

    @api.constrains('slug', 'min_amount', 'max_amount', 'currency_id', 'suggested')
    def _check_campaign(self):
        for c in self:
            if not re.match(r'^[a-z0-9]+(?:-[a-z0-9]+)*$', c.slug or '') or len(c.slug) > 60:
                raise ValidationError(_("Address: lowercase letters, numbers and hyphens, for example support-our-work."))
            if c.currency_id.name not in const.SUPPORTED_CURRENCIES:
                raise ValidationError(_("Crypto donations accept %s.", ', '.join(const.SUPPORTED_CURRENCIES)))
            if c.min_amount < const.MIN_AMOUNT and c.currency_id.name == 'USD':
                raise ValidationError(_("The minimum is at least 1.00 USD."))
            if c.min_amount <= 0 or c.max_amount < c.min_amount:
                raise ValidationError(_("The maximum must be higher than the minimum."))
            if not c._data()['suggested'] and not c.allow_custom:
                raise ValidationError(_("Add suggested amounts or allow a custom amount."))

    @api.onchange('name')
    def _onchange_name_slug(self):
        if self.name and not self.slug:
            self.slug = re.sub(r'[^a-z0-9]+', '-', self.name.lower()).strip('-')[:60] or False

    def _data(self):
        """ Campaign as the form checks see it (amounts in minor units). """
        self.ensure_one()
        dec = F.DECIMALS.get(self.currency_id.name, 2)
        lo, hi = round(self.min_amount * 10 ** dec), round(self.max_amount * 10 ** dec)
        sugg = [v for v in F.suggested_list(self.suggested, dec) if lo <= v <= hi or not self.allow_custom]
        return {'currency': self.currency_id.name, 'decimals': dec, 'suggested': sugg, 'min': lo, 'max': hi,
                'allow_custom': self.allow_custom, 'purposes': F.purposes_list(self.purposes)}

    def _fmt(self, minor):
        dec = F.DECIMALS.get(self.currency_id.name, 2)
        return ('%.' + str(dec) + 'f') % (minor / 10 ** dec)

    def action_view_donations(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'blokbay.donation', 'name': self.name, 'view_mode': 'tree,form',
                'domain': [('campaign_id', '=', self.id)]}

    def action_open_page(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': '/crypto-donation/%s' % self.slug, 'target': 'new'}


class BlokbayDonation(models.Model):
    _name = 'blokbay.donation'
    _description = "Crypto Donation"
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string="Donor", required=True)
    email = fields.Char(required=True)
    partner_id = fields.Many2one('res.partner', string="Contact")
    anonymous = fields.Boolean(help="The donor asked not to be named in public.")
    campaign_id = fields.Many2one('blokbay.donation.campaign', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='campaign_id.company_id', store=True)
    amount = fields.Monetary(currency_field='currency_id', required=True)
    currency_id = fields.Many2one('res.currency', required=True)
    purpose = fields.Char()
    message = fields.Text()
    state = fields.Selection([('draft', "Started"), ('paid', "Paid"), ('cancel', "Not paid")], default='draft', required=True, tracking=True, index=True)
    transaction_id = fields.Many2one('payment.transaction', readonly=True, copy=False)
    paid_date = fields.Datetime(readonly=True)
    coin = fields.Char(related='transaction_id.blokbay_coin')
    network = fields.Char(related='transaction_id.blokbay_network')
    tx_hash = fields.Char(related='transaction_id.blokbay_tx_hash', string="Blockchain Transaction")
    access_token = fields.Char(copy=False, readonly=True)
    ip_hash = fields.Char(string="Connection Hash", copy=False, readonly=True, index=True)

    @api.model
    def _ip_hash(self, ip):
        return hashlib.sha256(('blokbay-donation:%s' % (ip or '')).encode()).hexdigest()[:32]

    @api.model
    def _start(self, campaign, values, partner, ip=None):
        """ Creates the donation and its transaction (amount from the server only) and returns (donation, URL of the Blokbay page). """
        provider = self.env['payment.provider'].sudo().search([
            ('code', '=', 'blokbay'), ('state', 'in', ('enabled', 'test')), ('company_id', '=', campaign.company_id.id)], limit=1)
        if not provider:
            raise UserError(_("Crypto payments are not available right now."))
        amount = values['amount_minor'] / 10 ** values['decimals']
        donation = self.sudo().create({
            'name': values['name'], 'email': values['email'], 'partner_id': partner.id, 'anonymous': values['anonymous'],
            'campaign_id': campaign.id, 'amount': amount, 'currency_id': campaign.currency_id.id, 'purpose': values['purpose'] or False,
            'message': values['message'] or False, 'access_token': secrets.token_urlsafe(24), 'ip_hash': self._ip_hash(ip),
        })
        Tx = self.env['payment.transaction'].sudo()
        tx = Tx.create({
            'provider_id': provider.id, 'payment_method_id': self.env.ref('payment_blokbay.payment_method_blokbay_crypto').id,
            'amount': amount, 'currency_id': campaign.currency_id.id, 'partner_id': partner.id, 'operation': 'online_redirect',
            'reference': Tx._compute_reference('blokbay', prefix='DON-%s' % donation.id),
            'landing_route': '/crypto-donation/thanks/%s?token=%s' % (donation.id, donation.access_token),
        })
        donation.transaction_id = tx
        url = tx._get_specific_rendering_values({})['api_url']
        return donation, tx, url

    def _amount_txt(self):
        self.ensure_one()
        dec = F.DECIMALS.get(self.currency_id.name, 2)
        return ('%.' + str(dec) + 'f') % self.amount

    def _thanks_title(self):
        return _("Thank you, %s", self.name)

    def _summary_txt(self):
        self.ensure_one()
        if self.purpose:
            return _("Donation: %(amount)s %(currency)s (%(purpose)s)", amount=self._amount_txt(), currency=self.currency_id.name, purpose=self.purpose)
        return _("Donation: %(amount)s %(currency)s", amount=self._amount_txt(), currency=self.currency_id.name)

    def _hash_txt(self):
        return _("Blockchain transaction: %s", self.tx_hash or '')

    def _mark_paid(self, tx):
        for d in self.filtered(lambda x: x.state != 'paid'):
            d.write({'state': 'paid', 'paid_date': fields.Datetime.now()})
            d.message_post(body=_("Donation paid: %(amount)s %(currency)s.", amount=d._amount_txt(), currency=d.currency_id.name))
            if d.campaign_id.send_thanks_email:
                d.with_context(lang=d.partner_id.lang or self.env.lang)._send_thanks()

    def _send_thanks(self):
        self.ensure_one()
        c = self.campaign_id.with_context(lang=self.env.lang)
        amount = self._amount_txt()
        body = Markup('<p>%s</p><p>%s</p>') % (
            _("Dear %s,", self.name), c.thanks_message or _("Thank you for your donation."))
        body += Markup('<p>%s</p>') % _("Donation: %(amount)s %(currency)s to %(campaign)s.", amount=amount, currency=self.currency_id.name, campaign=c.name)
        if self.tx_hash:
            body += Markup('<p>%s</p>') % _("Blockchain transaction: %s", self.tx_hash)
        self.env['mail.mail'].sudo().create({
            'subject': _("Thank you for your donation to %s", c.name), 'body_html': body, 'email_to': self.email,
            'email_from': c.company_id.email_formatted or self.env.company.email_formatted, 'auto_delete': True,
        })
