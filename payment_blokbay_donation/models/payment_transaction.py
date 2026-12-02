# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import models


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    def _set_done(self, *args, **kwargs):
        txs = super()._set_done(*args, **kwargs)
        donations = self.env['blokbay.donation'].sudo().search([('transaction_id', 'in', txs.ids)])
        for d in donations:
            d._mark_paid(d.transaction_id)
        return txs

    def _set_canceled(self, *args, **kwargs):
        txs = super()._set_canceled(*args, **kwargs)
        self.env['blokbay.donation'].sudo().search([('transaction_id', 'in', txs.ids), ('state', '=', 'draft')]).write({'state': 'cancel'})
        return txs
