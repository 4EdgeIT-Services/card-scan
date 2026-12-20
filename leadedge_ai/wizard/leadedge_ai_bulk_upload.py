import re

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.mimetypes import guess_mimetype
from odoo.tools.translate import _

from ..models.leadedge_ai_ai_service import SUPPORTED_IMAGE_TYPES
from ..models.leadedge_ai_queue import AUTO_TARGET_SELECTION


def _natural_key(attachment):
    """Sort IMG_9 before IMG_10, so front/back pairs stay together."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', attachment.name or '')]


class LeadedgeAiBulkUpload(models.TransientModel):
    _name = 'leadedge_ai.bulk.upload'
    _description = 'Upload Business Cards'

    attachment_ids = fields.Many2many(
        'ir.attachment', 'leadedge_ai_bulk_upload_attachment_rel', 'wizard_id', 'attachment_id',
        string='Card Photos',
    )
    target = fields.Selection(
        AUTO_TARGET_SELECTION, string='Process Up To', required=True,
        default=lambda self: self.env['leadedge_ai.scan']._default_auto_target(),
    )
    paired = fields.Boolean(
        'Front and Back Photos',
        help="Each card has two photos, front then back, uploaded in file name order "
             "(for example IMG_0001 front, IMG_0002 back).",
    )

    def _check_attachments(self):
        attachments = self.attachment_ids
        if not attachments:
            raise UserError(_('Add at least one card photo.'))
        # Only files uploaded through this wizard, by this user: never someone else's attachments.
        if any(att.res_model != self._name or att.create_uid != self.env.user for att in attachments):
            raise UserError(_('Only photos uploaded in this window can be used.'))
        if self.paired and len(attachments) % 2:
            raise UserError(_(
                'With "Front and Back Photos", every card needs two photos, but %s were uploaded.', len(attachments),
            ))

    def action_upload(self):
        self.ensure_one()
        self._check_attachments()
        attachments = sorted(self.attachment_ids, key=_natural_key)
        skipped = [att.name for att in attachments if guess_mimetype(bytes(att.raw) if att.raw else b'') not in SUPPORTED_IMAGE_TYPES]
        if skipped:
            raise UserError(_(
                'Only JPEG, PNG and WebP photos can be read. Remove these files and try again: %s',
                ', '.join(skipped),
            ))

        cards = [attachments[i:i + 2] for i in range(0, len(attachments), 2)] if self.paired \
            else [[att] for att in attachments]
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        batch = self.env['leadedge_ai.batch'].create({
            'name': _('%(count)s cards, %(date)s', count=len(cards), date=now.strftime('%Y-%m-%d %H:%M')),
            'target': self.target,
        })
        self.env['leadedge_ai.scan'].create([{
            'image_front': card[0].raw,
            'image_back': card[1].raw if len(card) > 1 else False,
            'batch_id': batch.id,
            'auto_status': 'queued',
            'auto_target': self.target,
        } for card in cards])
        # The scans keep their own resized copy of each photo.
        self.attachment_ids.unlink()
        self.env['leadedge_ai.scan']._trigger_queue()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'leadedge_ai.batch',
            'res_id': batch.id,
            'view_mode': 'form',
            'target': 'current',
        }
