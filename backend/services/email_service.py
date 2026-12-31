"""
Email service for sending OTP and other authentication emails
"""
import logging
from typing import Optional
import aiosmtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import settings

logger = logging.getLogger(__name__)


async def send_email(
    to_email: str,
    subject: str,
    html_content: str,
    text_content: Optional[str] = None
) -> bool:
    """
    Send an email using SMTP
    
    Args:
        to_email: Recipient email address
        subject: Email subject
        html_content: HTML content of the email
        text_content: Plain text content (optional)
    
    Returns:
        True if email sent successfully, False otherwise
    """
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        logger.warning("SMTP credentials not configured. Email not sent.")
        logger.info(f"Would send email to {to_email}: {subject}")
        return False
    
    try:
        # Create message
        message = MIMEMultipart("alternative")
        message["From"] = f"{settings.EMAIL_FROM_NAME} <{settings.EMAIL_FROM}>"
        message["To"] = to_email
        message["Subject"] = subject
        
        # Add text and HTML parts
        if text_content:
            text_part = MIMEText(text_content, "plain")
            message.attach(text_part)
        
        html_part = MIMEText(html_content, "html")
        message.attach(html_part)
        
        # Connect and send
        await aiosmtplib.send(
            message,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASSWORD,
            start_tls=settings.SMTP_USE_TLS,
        )
        
        logger.info(f"Email sent successfully to {to_email}")
        return True
    
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {str(e)}")
        return False


async def send_otp_email(email: str, otp_code: str, expires_minutes: int = 10) -> bool:
    """
    Send OTP verification email
    
    Args:
        email: Recipient email address
        otp_code: OTP code to send
        expires_minutes: OTP expiration time in minutes
    
    Returns:
        True if email sent successfully, False otherwise
    """
    app_name = settings.PROJECT_NAME
    brand = app_name.lower()
    subject = f"Your {app_name} sign-in code"

    # Modern, minimal, monochrome email template. Uses tables + inline styles
    # so it renders consistently in Gmail, Outlook, Apple Mail, etc.
    html_content = f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="color-scheme" content="light only" />
  <meta name="supported-color-schemes" content="light only" />
  <title>{app_name} verification code</title>
</head>
<body style="margin:0;padding:0;background:#f5f5f4;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Inter',Roboto,'Helvetica Neue',Arial,sans-serif;color:#0a0a0a;-webkit-font-smoothing:antialiased;">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;">
    Your {app_name} sign-in code is {otp_code}. Expires in {expires_minutes} minutes.
  </div>

  <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background:#f5f5f4;padding:40px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="460" style="width:100%;max-width:460px;">

          <tr>
            <td style="padding:0 0 24px 0;">
              <span style="display:inline-block;font-size:18px;font-weight:600;letter-spacing:-0.03em;color:#0a0a0a;">{brand}</span>
            </td>
          </tr>

          <tr>
            <td style="background:#ffffff;border:1px solid #e5e5e5;border-radius:16px;padding:32px;">
              <h1 style="margin:0 0 8px 0;font-size:20px;line-height:28px;font-weight:600;letter-spacing:-0.01em;color:#0a0a0a;">
                Your sign-in code
              </h1>
              <p style="margin:0 0 24px 0;font-size:14px;line-height:22px;color:#525252;">
                Use the code below to continue signing in to {app_name}. It expires in {expires_minutes} minutes.
              </p>

              <div style="background:#fafafa;border:1px solid #e5e5e5;border-radius:12px;padding:20px 16px;text-align:center;margin:0 0 24px 0;">
                <div style="font-family:'SFMono-Regular',Menlo,Consolas,'Liberation Mono',monospace;font-size:32px;line-height:40px;font-weight:600;letter-spacing:0.28em;color:#0a0a0a;">
                  {otp_code}
                </div>
              </div>

              <p style="margin:0 0 4px 0;font-size:13px;line-height:20px;color:#737373;">
                If you didn&rsquo;t request this code, you can safely ignore this email.
              </p>
              <p style="margin:0;font-size:13px;line-height:20px;color:#737373;">
                Never share this code with anyone &mdash; {app_name} will never ask for it.
              </p>
            </td>
          </tr>

          <tr>
            <td style="padding:20px 4px 0 4px;">
              <p style="margin:0;font-size:12px;line-height:18px;color:#a3a3a3;text-align:center;">
                Sent by {app_name} &middot; This is an automated message, please do not reply.
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    text_content = (
        f"{app_name} sign-in code\n\n"
        f"Your verification code is: {otp_code}\n"
        f"This code expires in {expires_minutes} minutes.\n\n"
        "If you didn't request this code, you can safely ignore this email.\n"
        f"Never share this code with anyone — {app_name} will never ask for it.\n\n"
        f"— {app_name}\n"
    )

    return await send_email(email, subject, html_content, text_content)


async def send_welcome_email(email: str, name: Optional[str] = None) -> bool:
    """
    Send welcome email to new users
    
    Args:
        email: Recipient email address
        name: User's name
    
    Returns:
        True if email sent successfully, False otherwise
    """
    app_name = settings.PROJECT_NAME
    brand = app_name.lower()
    logo_url = f"{settings.FRONTEND_URL.rstrip('/')}/favicon.svg"
    greeting = f"Hey {name}," if name else "Hey there,"
    subject = f"Welcome to {app_name}"

    html_content = f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="color-scheme" content="light only" />
  <meta name="supported-color-schemes" content="light only" />
  <title>Welcome to {app_name}</title>
</head>
<body style="margin:0;padding:0;background:#f5f5f4;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Inter',Roboto,'Helvetica Neue',Arial,sans-serif;color:#0a0a0a;-webkit-font-smoothing:antialiased;">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;">
    Your {app_name} account is ready. Chat once, and your agents take it from there.
  </div>

  <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background:#f5f5f4;padding:40px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="460" style="width:100%;max-width:460px;">

          <tr>
            <td style="padding:0 0 24px 0;">
              <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td style="padding:0 10px 0 0;vertical-align:middle;">
                    <img src="{logo_url}" width="32" height="28" alt="{app_name} logo" style="display:block;border:0;outline:none;text-decoration:none;width:32px;height:28px;" />
                  </td>
                  <td style="vertical-align:middle;">
                    <span style="display:inline-block;font-size:18px;font-weight:600;letter-spacing:-0.03em;color:#0a0a0a;">{brand}</span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <tr>
            <td style="background:#ffffff;border:1px solid #e5e5e5;border-radius:16px;padding:32px;">
              <h1 style="margin:0 0 8px 0;font-size:22px;line-height:28px;font-weight:600;letter-spacing:-0.015em;color:#0a0a0a;">
                Welcome to {brand}.
              </h1>
              <p style="margin:0 0 20px 0;font-size:14px;line-height:22px;color:#525252;">
                {greeting} your account is ready. {app_name} is your AI executive &mdash; hand it a task, and a team of agents handles the rest.
              </p>

              <div style="margin:0 0 24px 0;">
                <p style="margin:0 0 10px 0;font-size:13px;line-height:20px;color:#0a0a0a;font-weight:500;">
                  A few ways to get started
                </p>
                <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%">
                  <tr>
                    <td style="padding:10px 12px;border:1px solid #e5e5e5;border-radius:10px;background:#fafafa;">
                      <p style="margin:0;font-size:13px;line-height:20px;color:#0a0a0a;">
                        <span style="color:#737373;">&rarr;&nbsp;</span> Research a market, company, or opportunity and turn it into a concise brief.
                      </p>
                    </td>
                  </tr>
                  <tr><td style="height:8px;line-height:8px;font-size:0;">&nbsp;</td></tr>
                  <tr>
                    <td style="padding:10px 12px;border:1px solid #e5e5e5;border-radius:10px;background:#fafafa;">
                      <p style="margin:0;font-size:13px;line-height:20px;color:#0a0a0a;">
                        <span style="color:#737373;">&rarr;&nbsp;</span> Draft outreach, follow-ups, and internal updates from a single prompt.
                      </p>
                    </td>
                  </tr>
                  <tr><td style="height:8px;line-height:8px;font-size:0;">&nbsp;</td></tr>
                  <tr>
                    <td style="padding:10px 12px;border:1px solid #e5e5e5;border-radius:10px;background:#fafafa;">
                      <p style="margin:0;font-size:13px;line-height:20px;color:#0a0a0a;">
                        <span style="color:#737373;">&rarr;&nbsp;</span> Coordinate a multi-step workflow while your agents keep you posted.
                      </p>
                    </td>
                  </tr>
                </table>
              </div>

              <p style="margin:0 0 4px 0;font-size:13px;line-height:20px;color:#737373;">
                Reply to this email if you get stuck &mdash; a human will read it.
              </p>
              <p style="margin:0;font-size:13px;line-height:20px;color:#737373;">
                Glad to have you here.
              </p>
            </td>
          </tr>

          <tr>
            <td style="padding:20px 4px 0 4px;">
              <p style="margin:0;font-size:12px;line-height:18px;color:#a3a3a3;text-align:center;">
                Sent by {app_name} &middot; You&rsquo;re receiving this because you just signed up.
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    text_content = (
        f"Welcome to {app_name}\n\n"
        f"{greeting} your account is ready. {app_name} is your AI executive — "
        "hand it a task, and a team of agents handles the rest.\n\n"
        "A few ways to get started:\n"
        "  → Research a market, company, or opportunity and turn it into a concise brief.\n"
        "  → Draft outreach, follow-ups, and internal updates from a single prompt.\n"
        "  → Coordinate a multi-step workflow while your agents keep you posted.\n\n"
        "Reply to this email if you get stuck — a human will read it.\n"
        "Glad to have you here.\n\n"
        f"— {app_name}\n"
    )

    return await send_email(email, subject, html_content, text_content)

