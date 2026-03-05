import base64
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText


def get_user_email(service) -> str:
    """Get the authenticated user's email address."""
    profile = service.users().getProfile(userId="me").execute()
    return profile["emailAddress"]


def send_summary_email(
    service,
    user_email: str,
    subject: str,
    html_body: str,
) -> dict:
    """Send an HTML email via Gmail API."""
    message = MIMEMultipart("alternative")
    message["To"] = user_email
    message["From"] = user_email
    message["Subject"] = subject

    html_part = MIMEText(html_body, "html")
    message.attach(html_part)

    encoded = base64.urlsafe_b64encode(message.as_bytes()).decode()

    result = service.users().messages().send(
        userId="me",
        body={"raw": encoded},
    ).execute()

    return result
