"""Import recent resume attachments from QQ Mail via IMAP.

Credentials are read from environment variables:
  QQ_EMAIL_ACCOUNT: e.g. 610723892@qq.com
  QQ_EMAIL_AUTH_CODE: QQ mail IMAP authorization code
"""

import argparse
import email
import imaplib
import os
import re
import zipfile
from datetime import datetime, timedelta
from email.header import decode_header
from pathlib import Path
from zoneinfo import ZoneInfo


ALLOWED_EXTS = {".pdf", ".doc", ".docx", ".txt", ".zip", ".rar"}
RESUME_EXTS = {".pdf", ".doc", ".docx", ".txt"}
KEYWORDS = ["简历", "resume", "cv", "应聘", "求职", "候选人"]


def decode_mime(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for payload, charset in decode_header(value):
        if isinstance(payload, bytes):
            encodings = []
            if charset and str(charset).lower() not in ("unknown-8bit", "x-unknown"):
                encodings.append(charset)
            encodings.extend(["utf-8", "gb18030", "gbk", "latin1"])
            decoded = ""
            for enc in encodings:
                try:
                    decoded = payload.decode(enc, errors="ignore")
                    break
                except LookupError:
                    continue
            parts.append(decoded)
        else:
            parts.append(payload)
    return "".join(parts)


def safe_name(value: str, limit: int = 120) -> str:
    value = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", value).strip()
    value = re.sub(r"\s+", " ", value)
    return (value[:limit] or "unnamed").strip(" ._") or "unnamed"


def has_keyword(value: str) -> bool:
    lower = value.lower()
    return any(k.lower() in lower for k in KEYWORDS)


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 10000):
        candidate = path.with_name(f"{stem}_{i}{suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Cannot create unique path for {path}")


def save_attachment(part, out_dir: Path, prefix: str) -> Path | None:
    filename = decode_mime(part.get_filename())
    if not filename:
        return None
    filename = safe_name(filename)
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTS:
        return None
    payload = part.get_payload(decode=True)
    if not payload:
        return None
    target = out_dir / f"{prefix}_{filename}"
    if target.exists():
        return target
    final_path = unique_path(target)
    final_path.write_bytes(payload)
    return final_path


def extract_zip(path: Path, out_dir: Path) -> list[Path]:
    extracted = []
    if path.suffix.lower() != ".zip":
        return extracted
    target_dir = out_dir / f"extracted_{path.stem}"
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(path) as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                name = safe_name(Path(member.filename).name)
                if Path(name).suffix.lower() not in RESUME_EXTS:
                    continue
                data = zf.read(member)
                final_path = unique_path(target_dir / name)
                final_path.write_bytes(data)
                extracted.append(final_path)
    except Exception as exc:
        print(f"[WARN] ZIP解压失败: {path.name}: {exc}")
    return extracted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--out", default="imports/qq_recent_resumes")
    parser.add_argument("--keyword-only", action="store_true")
    parser.add_argument("--max-emails", type=int, default=0)
    args = parser.parse_args()

    account = os.environ.get("QQ_EMAIL_ACCOUNT", "").strip()
    auth_code = os.environ.get("QQ_EMAIL_AUTH_CODE", "").strip()
    if account and "@" not in account:
        account = f"{account}@qq.com"
    if not account or not auth_code:
        raise SystemExit(
            "Missing QQ_EMAIL_ACCOUNT or QQ_EMAIL_AUTH_CODE environment variable"
        )

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    since_dt = datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=args.days)
    since = since_dt.strftime("%d-%b-%Y")

    print(f"连接QQ邮箱IMAP，扫描最近{args.days}天邮件附件...")
    mail = imaplib.IMAP4_SSL("imap.qq.com")
    mail.login(account, auth_code)
    mail.select("INBOX")

    status, data = mail.search(None, f'(SINCE "{since}")')
    if status != "OK":
        raise SystemExit(f"搜索邮件失败: {status}")
    ids = list(reversed(data[0].split()))
    if args.max_emails:
        ids = ids[: args.max_emails]
    print(f"找到邮件 {len(ids)} 封")

    attachments = []
    resume_files = []
    for idx, mail_id in enumerate(ids, 1):
        status, msg_data = mail.fetch(mail_id, "(RFC822)")
        if status != "OK" or not msg_data or not msg_data[0]:
            print(f"[{idx}/{len(ids)}] 读取失败: {mail_id!r}")
            continue

        msg = email.message_from_bytes(msg_data[0][1])
        subject = decode_mime(msg.get("Subject"))
        sender = decode_mime(msg.get("From"))
        date_raw = msg.get("Date", "")
        try:
            msg_dt = email.utils.parsedate_to_datetime(date_raw)
            if msg_dt.tzinfo is None:
                msg_dt = msg_dt.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
            msg_dt_local = msg_dt.astimezone(ZoneInfo("Asia/Shanghai"))
            if msg_dt_local < since_dt:
                continue
            date_prefix = msg_dt.strftime("%Y%m%d_%H%M")
        except Exception:
            date_prefix = datetime.now(ZoneInfo("Asia/Shanghai")).strftime(
                "%Y%m%d_%H%M"
            )
        prefix = safe_name(f"{date_prefix}_{sender}", 70)
        subj_match = has_keyword(subject)

        saved_this_email = 0
        for part in msg.walk():
            disp = part.get("Content-Disposition", "")
            if "attachment" not in disp.lower():
                continue
            filename = decode_mime(part.get_filename())
            if args.keyword_only and not (subj_match or has_keyword(filename)):
                continue
            saved = save_attachment(part, out_dir, prefix)
            if not saved:
                continue
            attachments.append(str(saved))
            saved_this_email += 1
            if saved.suffix.lower() in RESUME_EXTS:
                resume_files.append(str(saved))
            if saved.suffix.lower() == ".zip":
                for extracted in extract_zip(saved, out_dir):
                    resume_files.append(str(extracted))
                    print(f"  解压: {extracted}")
            print(f"  下载: {saved}")
        if saved_this_email:
            print(f"[{idx}/{len(ids)}] {subject} -> {saved_this_email}个附件")

    mail.logout()

    # Deduplicate by resolved path while preserving order.
    seen = set()
    unique_resumes = []
    for p in resume_files:
        rp = str(Path(p).resolve())
        if rp not in seen:
            seen.add(rp)
            unique_resumes.append(rp)

    manifest = {
        "account": account,
        "days": args.days,
        "since": since,
        "output_dir": str(out_dir),
        "attachments": attachments,
        "resume_files": unique_resumes,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text("\n", encoding="utf-8")
    manifest_path.write_text(
        __import__("json").dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n完成")
    print(f"附件总数: {len(attachments)}")
    print(f"可审查简历文件: {len(unique_resumes)}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
