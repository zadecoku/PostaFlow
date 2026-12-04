import smtplib
from email.message import EmailMessage

from flask import current_app, session


class EmailService:
    def send(self, to_email, subject, text_body, html_body=None):
        smtp_host = current_app.config.get("SMTP_HOST", "")
        smtp_from = current_app.config.get("SMTP_FROM", "")
        if smtp_host and smtp_from:
            message = EmailMessage()
            message["From"] = smtp_from
            message["To"] = to_email
            message["Subject"] = subject
            message.set_content(text_body)
            if html_body:
                message.add_alternative(html_body, subtype="html")

            with smtplib.SMTP(
                smtp_host,
                current_app.config.get("SMTP_PORT", 587),
                timeout=15,
            ) as smtp:
                if current_app.config.get("SMTP_USE_TLS", True):
                    smtp.starttls()
                username = current_app.config.get("SMTP_USERNAME", "")
                password = current_app.config.get("SMTP_PASSWORD", "")
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
            return

        if current_app.config.get("APP_ENV") == "development":
            previews = session.setdefault("email_previews", [])
            previews.append({
                "to": to_email,
                "subject": subject,
                "text": text_body,
                "html": html_body,
            })
            session["email_previews"] = previews[-10:]


def verification_email(name, verification_url):
    subject = "Verifikoni email-in tuaj në PostaFlow"
    text = (
        f"Përshëndetje {name},\n\n"
        "Përdorni këtë lidhje për të verifikuar email-in tuaj:\n"
        f"{verification_url}\n\n"
        "Lidhja skadon pas 24 orësh."
    )
    html = (
        "<p>Përshëndetje,</p>"
        "<p>Përdorni lidhjen më poshtë për të verifikuar email-in tuaj:</p>"
        f'<p><a href="{verification_url}">Verifiko email-in</a></p>'
        "<p>Lidhja skadon pas 24 orësh.</p>"
    )
    return subject, text, html


def password_reset_email(name, reset_url):
    subject = "Rivendosni fjalëkalimin në PostaFlow"
    text = (
        f"Përshëndetje {name},\n\n"
        "Përdorni këtë lidhje për të vendosur një fjalëkalim të ri:\n"
        f"{reset_url}\n\n"
        "Lidhja është njëpërdorimshe dhe skadon shpejt."
    )
    html = (
        "<p>Përshëndetje,</p>"
        "<p>Përdorni lidhjen më poshtë për të vendosur një fjalëkalim të ri:</p>"
        f'<p><a href="{reset_url}">Rivendos fjalëkalimin</a></p>'
        "<p>Lidhja është njëpërdorimshe dhe skadon shpejt.</p>"
    )
    return subject, text, html
