import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from backend.module2_store import list_email_drafts, update_email_draft, get_email_message
from backend.module2_service import _call_groq_drafting

def fix_empty_drafts():
    drafts = list_email_drafts()
    for d in drafts:
        if not d.get('body_text'):
            msg = get_email_message(d['message_id'])
            if msg:
                print(f"Fixing empty draft for message {msg['id']} ({msg['subject']})")
                from backend.module2_api import EmailRecord
                record = EmailRecord(**{k: v for k, v in msg.items() if k in EmailRecord.__annotations__})
                # Set default summary if missing
                summary = msg.get("ai_summary") or msg.get("snippet") or ""
                draft_body = _call_groq_drafting(record, summary)
                if draft_body:
                    update_email_draft(d['id'], body_text=draft_body)
                    print(f"Draft updated! Body:\n{draft_body}")
                else:
                    print("Failed to generate draft body.")
            else:
                print("Message not found for draft", d['id'])

if __name__ == '__main__':
    fix_empty_drafts()
