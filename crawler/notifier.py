import logging
import os
import smtplib
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)


def send_alert(opportunities, smtp_host, smtp_port, smtp_user, smtp_password,
               from_addr, to_addrs, csv_path=None):
    if not opportunities:
        return

    to_list = [a.strip() for a in (to_addrs if isinstance(to_addrs, list) else to_addrs.split(",")) if a.strip()]

    msg = MIMEMultipart("mixed")
    msg["From"] = from_addr
    msg["To"] = ", ".join(to_list)
    msg["Subject"] = f"[SAM.gov] {len(opportunities)} New Contract Opportunit{'y' if len(opportunities) == 1 else 'ies'}"

    preview = opportunities[:25]
    rows = ""
    for opp in preview:
        nid = opp.get("noticeId", "")
        url = f"https://sam.gov/opp/{nid}/view" if nid else "#"
        deadline = opp.get("responseDeadLine") or "—"
        rows += (
            f"<tr>"
            f"<td><a href='{url}'>{opp.get('title', 'N/A')}</a></td>"
            f"<td>{opp.get('fullParentPathName') or opp.get('departmentName', '')}</td>"
            f"<td>{opp.get('naicsCode', '')}</td>"
            f"<td>{opp.get('typeOfSetAsideDescription') or opp.get('typeOfSetAside', '')}</td>"
            f"<td>{deadline}</td>"
            f"</tr>"
        )

    overflow = f"<p><em>…and {len(opportunities) - 25} more in the attached CSV.</em></p>" if len(opportunities) > 25 else ""

    html = f"""
    <html><body style="font-family:Arial,sans-serif;font-size:14px;">
    <h2 style="color:#003366;">{len(opportunities)} New SAM.gov Contract Opportunities</h2>
    <table border="1" cellpadding="6" cellspacing="0"
           style="border-collapse:collapse;width:100%;font-size:13px;">
      <thead><tr style="background:#003366;color:#fff;">
        <th>Title</th><th>Agency</th><th>NAICS</th><th>Set-Aside</th><th>Deadline</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>
    {overflow}
    <p style="color:#666;font-size:12px;">Full details in attached CSV.</p>
    </body></html>
    """
    msg.attach(MIMEText(html, "html"))

    if csv_path and os.path.exists(csv_path):
        with open(csv_path, "rb") as f:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(f.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{os.path.basename(csv_path)}"')
        msg.attach(part)

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.sendmail(from_addr, to_list, msg.as_string())
        logger.info("Alert sent → %s", to_list)
    except Exception as e:
        logger.error("Failed to send alert: %s", e)


def send_watch_alert(changes, smtp_host, smtp_port, smtp_user, smtp_password,
                     from_addr, to_addrs, attachments=None):
    """Email a summary of changes detected on watched solicitations.

    attachments: optional list of file paths (e.g. requirements-matrix CSVs) to attach.
    """
    if not changes:
        return

    to_list = [a.strip() for a in (to_addrs if isinstance(to_addrs, list) else to_addrs.split(",")) if a.strip()]
    attachments = [a for a in (attachments or []) if os.path.exists(a)]

    n = len(changes)
    msg = MIMEMultipart("mixed")
    msg["From"] = from_addr
    msg["To"] = ", ".join(to_list)
    msg["Subject"] = f"[SAM.gov WATCH] {n} update{'s' if n != 1 else ''} on a tracked solicitation"

    rows = ""
    for c in changes:
        url = c.get("url") or "#"
        rows += (
            f"<tr>"
            f"<td><strong>{c.get('label', '')}</strong><br>"
            f"<span style='color:#666;font-size:12px;'>{c.get('solnum', '')}</span></td>"
            f"<td><strong>{c.get('change', '')}</strong></td>"
            f"<td>{c.get('detail', '')}</td>"
            f"<td><a href='{url}'>open</a></td>"
            f"</tr>"
        )

    attach_note = ""
    if attachments:
        names = ", ".join(os.path.basename(a) for a in attachments)
        attach_note = (
            f"<p style='background:#fff3cd;padding:10px;border-left:4px solid #856404;'>"
            f"📎 <strong>Draft requirements matrix attached</strong> ({names}) — auto-extracted by "
            f"the RFP shredder. <em>Verify against the solicitation before use.</em></p>"
        )

    html = f"""
    <html><body style="font-family:Arial,sans-serif;font-size:14px;">
    <h2 style="color:#7a0000;">SAM.gov Watch — {n} update{'s' if n != 1 else ''}</h2>
    <p>A solicitation you're tracking has changed. Review and act before the quote deadline.</p>
    <table border="1" cellpadding="6" cellspacing="0"
           style="border-collapse:collapse;width:100%;font-size:13px;">
      <thead><tr style="background:#7a0000;color:#fff;">
        <th>Solicitation</th><th>Change</th><th>Detail</th><th>Link</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>
    {attach_note}
    <p style="color:#666;font-size:12px;">Tracked via the watch list in config.yaml.</p>
    </body></html>
    """
    msg.attach(MIMEText(html, "html"))

    for path in attachments:
        with open(path, "rb") as fh:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(fh.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{os.path.basename(path)}"')
        msg.attach(part)

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.sendmail(from_addr, to_list, msg.as_string())
        logger.info("Watch alert sent → %s", to_list)
    except Exception as e:
        logger.error("Failed to send watch alert: %s", e)


def send_deadline_alert(reminders, smtp_host, smtp_port, smtp_user, smtp_password,
                        from_addr, to_addrs):
    """Email countdown reminders for approaching bid deadlines.

    reminders: list of dicts with keys: label, solnum, days_remaining, deadline_str, url
    """
    if not reminders:
        return

    to_list = [a.strip() for a in (to_addrs if isinstance(to_addrs, list) else to_addrs.split(",")) if a.strip()]

    most_urgent = min(r["days_remaining"] for r in reminders)
    subject = (
        f"[BID DEADLINE] {most_urgent} day{'s' if most_urgent != 1 else ''} remaining — "
        + reminders[0]["label"][:50]
    )

    rows = ""
    for r in reminders:
        urgency_color = "#b71c1c" if r["days_remaining"] <= 1 else "#e65100" if r["days_remaining"] <= 3 else "#1565c0"
        rows += (
            f"<tr>"
            f"<td><strong>{r['label']}</strong><br>"
            f"<span style='color:#666;font-size:12px;'>{r['solnum']}</span></td>"
            f"<td style='color:{urgency_color};font-weight:bold;font-size:16px;text-align:center;'>"
            f"{r['days_remaining']} day{'s' if r['days_remaining'] != 1 else ''}</td>"
            f"<td>{r['deadline_str']}</td>"
            f"<td><a href='{r.get('url', '#')}'>open on SAM.gov</a></td>"
            f"</tr>"
        )

    html = f"""
    <html><body style="font-family:Arial,sans-serif;font-size:14px;">
    <h2 style="color:#b71c1c;">&#9888; Bid Deadline Approaching</h2>
    <p>You have an upcoming response deadline for a tracked solicitation. Submit before the cutoff.</p>
    <table border="1" cellpadding="8" cellspacing="0"
           style="border-collapse:collapse;width:100%;font-size:13px;">
      <thead><tr style="background:#b71c1c;color:#fff;">
        <th>Solicitation</th><th>Days Left</th><th>Deadline</th><th>Link</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>
    <p style="color:#666;font-size:12px;">Tracked via the watch list in config.yaml.</p>
    </body></html>
    """

    msg = MIMEMultipart("mixed")
    msg["From"] = from_addr
    msg["To"] = ", ".join(to_list)
    msg["Subject"] = subject
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.sendmail(from_addr, to_list, msg.as_string())
        logger.info("Deadline alert sent → %s (%d reminder(s))", to_list, len(reminders))
    except Exception as e:
        logger.error("Failed to send deadline alert: %s", e)
