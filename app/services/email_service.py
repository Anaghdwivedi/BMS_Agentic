import html as _html
import re
from typing import List
from app.core.config import settings
from app.core.logger import get_logger

_SAFE_PATH = re.compile(r"[^a-zA-Z0-9_\-]")

logger = get_logger(__name__)

class EmailService:
    """
    Service for sending automated emails via SendGrid.
    Used for dispatching tender queries, corrigendum alerts, etc.
    """

    def __init__(self):
        self.api_key = settings.SENDGRID_API_KEY
        self.default_from_email = settings.DEFAULT_FROM_EMAIL
        if not self.api_key:
            logger.warning("[EmailService] No SENDGRID_API_KEY found in settings.")

    def send_tender_queries(self, to_email: str, queries: List[dict], tender_id: str, from_email: str = None, email_type: str = "pre_bid") -> bool:
        """
        Sends a list of generated queries to the tender authority.
        Also saves the draft to outputs/{tender_id}/emails/ and prints to terminal.

        email_type: "pre_bid" (Stage 2) or "followup" (Stage 4). Controls subject
        line and saved filename so Stage 4's email is not treated as a duplicate
        of Stage 2's and does not overwrite the same HTML file.
        """
        from_email = from_email or self.default_from_email

        if email_type == "followup":
            subject = f"Post-Meeting Follow-up Queries: Tender {tender_id}"
            intro_line = "Following our pre-bid meeting, please find below our remaining clarification queries:"
        else:
            subject = f"Pre-Bid Clarification Queries: Tender {tender_id}"
            intro_line = "Please find below our queries regarding the technical and financial requirements for the subject tender:"
        
        # Build HTML table — escape all LLM-generated content to prevent injection
        rows = ""
        for q in queries:
            cat   = _html.escape(str(q.get("category", "")))
            quest = _html.escape(str(q.get("question", "")))
            prio  = _html.escape(str(q.get("priority", "")))
            rows += (
                f"<tr>"
                f"<td style='border:1px solid #ddd; padding:8px;'>{cat}</td>"
                f"<td style='border:1px solid #ddd; padding:8px;'>{quest}</td>"
                f"<td style='border:1px solid #ddd; padding:8px;'>{prio}</td>"
                f"</tr>"
            )

        safe_subject = _html.escape(subject)
        html_content = f"""
        <html>
        <body style='font-family: sans-serif;'>
            <h2>{safe_subject}</h2>
            <p>Dear Tender Authority,</p>
            <p>{intro_line}</p>
            <table style='width:100%; border-collapse: collapse;'>
                <tr style='background-color: #f2f2f2;'>
                    <th style='border:1px solid #ddd; padding:8px; text-align:left;'>Category</th>
                    <th style='border:1px solid #ddd; padding:8px; text-align:left;'>Question</th>
                    <th style='border:1px solid #ddd; padding:8px; text-align:left;'>Priority</th>
                </tr>
                {rows}
            </table>
            <p>Regards,<br>Bid Automation Team (Ooumph Limited)</p>
        </body>
        </html>
        """

        # ── 1. Display in Terminal ──────────────────────────────────────────
        self._display_email_to_terminal(to_email, subject, queries)

        # ── 2. Save to Output File ───────────────────────────────────────────
        self._save_email_to_file(tender_id, subject, html_content)

        # ── 3. Send via SendGrid (if API key exists) ────────────────────────
        if not self.api_key:
            logger.info("[EmailService] No SendGrid API Key — skipping real dispatch.")
            return True # Return true as we've "handled" it by saving/displaying

        try:
            from sendgrid import SendGridAPIClient
            from sendgrid.helpers.mail import Mail
        except ImportError:
            logger.warning("[EmailService] 'sendgrid' library not installed. Cannot send email.")
            return True

        message = Mail(
            from_email=from_email,
            to_emails=to_email,
            subject=subject,
            html_content=html_content
        )

        try:
            sg = SendGridAPIClient(self.api_key)
            response = sg.send(message)
            logger.info(f"[EmailService] Email sent for {tender_id}. Status Code: {response.status_code}")
            return response.status_code in [200, 201, 202]
        except Exception as e:
            logger.error(f"[EmailService] Failed to send email: {e}")
            return False

    def _display_email_to_terminal(self, to: str, subject: str, queries: List[dict]):
        print("\n" + "="*60)
        print("📧  DRAFT EMAIL DISPATCH")
        print("="*60)
        print(f"To:      {to}")
        print(f"Subject: {subject}")
        print("-" * 60)
        print("Body Content (Table Summary):")
        for i, q in enumerate(queries, 1):
            print(f"  {i}. [{q.get('category')}] {q.get('question')} (Priority: {q.get('priority')})")
        print("-" * 60)
        print("Regards, Bid Automation Team")
        print("="*60 + "\n")

    def _save_email_to_file(self, tender_id: str, subject: str, content: str):
        import os
        # Sanitize tender_id before using it as a path component — prevents path traversal
        safe_tid     = _SAFE_PATH.sub("_", str(tender_id))
        safe_subject = "".join([c for c in subject if c.isalnum() or c in (' ', '-', '_')]).rstrip()
        email_dir = f"outputs/{safe_tid}/emails"
        os.makedirs(email_dir, exist_ok=True)

        filepath = os.path.join(email_dir, f"{safe_subject[:120]}.html")
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            logger.info(f"[EmailService] Email saved to: {filepath}")
        except Exception as e:
            logger.error(f"[EmailService] Failed to save email: {e}")
