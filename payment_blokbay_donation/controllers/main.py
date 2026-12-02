# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import logging
from datetime import timedelta

from odoo import _, fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import consteq, email_normalize

from odoo.addons.payment.controllers.post_processing import PaymentPostProcessing

from ..models import donation_form as F

_logger = logging.getLogger(__name__)

MAX_PER_HOUR = 10  # donations started per connection and hour (light protection; real donors are never blocked below this)


class BlokbayDonationController(http.Controller):

    def _campaign(self, slug):
        campaign = request.env['blokbay.donation.campaign'].sudo().search([('slug', '=', slug or '-'), ('active', '=', True)], limit=1)
        if not campaign or not (campaign.is_published or request.env.user.has_group('base.group_user')):
            return None
        return campaign

    def _render(self, campaign, errors=None, form=None):
        data = campaign._data()
        return request.render('payment_blokbay_donation.donation_page', {
            'campaign': campaign, 'data': data, 'errors': errors or [], 'form': form or {},
            'suggested': [(v, campaign._fmt(v)) for v in data['suggested']],
            'min_txt': campaign._fmt(data['min']), 'max_txt': campaign._fmt(data['max']),
            'limits_txt': _("From %(min)s to %(max)s %(currency)s.", min=campaign._fmt(data['min']), max=campaign._fmt(data['max']), currency=data['currency']),
            'step': '1' if data['decimals'] == 0 else '0.%s1' % ('0' * (data['decimals'] - 1)),
        })

    @http.route(['/crypto-donation/<string:slug>'], type='http', auth='public', website=True, sitemap=True, methods=['GET'])
    def donation_page(self, slug, **kw):
        campaign = self._campaign(slug)
        if not campaign:
            raise request.not_found()
        return self._render(campaign)

    @http.route(['/crypto-donation/<string:slug>/donate'], type='http', auth='public', website=True, sitemap=False, methods=['POST'])
    def donation_submit(self, slug, **post):
        """ The form is protected by the CSRF token of Odoo; every value is checked again here against the campaign, and the amount of the
        transaction comes from the server. """
        campaign = self._campaign(slug)
        if not campaign:
            raise request.not_found()
        values, errors = F.validate(campaign._data(), post)
        ip = request.httprequest.remote_addr
        Donation = request.env['blokbay.donation'].sudo()
        since = fields.Datetime.now() - timedelta(hours=1)
        if not errors and Donation.search_count([('ip_hash', '=', Donation._ip_hash(ip)), ('create_date', '>=', since)]) >= MAX_PER_HOUR:
            errors = ['rate']
        if errors:
            return self._render(campaign, errors, post)
        partner = request.env.user.partner_id if not request.env.user._is_public() else self._partner(values)
        try:
            donation, tx, url = Donation._start(campaign, values, partner, ip=ip)
        except (UserError, ValidationError):
            _logger.info("Blokbay donations: payment not started for %s", campaign.slug, exc_info=True)
            return self._render(campaign, ['payment'], post)
        PaymentPostProcessing.monitor_transaction(tx)
        return request.redirect(url, local=False)

    def _partner(self, values):
        Partner = request.env['res.partner'].sudo()
        email = email_normalize(values['email'])
        # An anonymous visitor reuses a contact only on the exact normalized address ('=' has no wildcard characters, unlike =ilike)
        # and never the contact of an internal user. Otherwise a new contact is created.
        partner = Partner.browse()
        if email:
            partner = Partner.search([('email_normalized', '=', email), ('partner_share', '=', True)], limit=1)
        return partner or Partner.create({'name': values['name'], 'email': values['email']})

    @http.route(['/crypto-donation/thanks/<int:donation_id>'], type='http', auth='public', website=True, sitemap=False)
    def donation_thanks(self, donation_id, token=None, **kw):
        donation = request.env['blokbay.donation'].sudo().browse(donation_id).exists()
        if not donation or not token or not donation.access_token or not consteq(donation.access_token, token):
            raise request.not_found()
        return request.render('payment_blokbay_donation.donation_thanks', {'donation': donation, 'campaign': donation.campaign_id})
