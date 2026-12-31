import os
import resend
from dotenv import load_dotenv

load_dotenv()

resend.api_key = os.getenv("RESEND_API_KEY")

response = resend.Emails.send({
    "from": os.getenv("EMAIL_FROM"),
    "to": os.getenv("EMAIL_TO"),
    "subject": "Cakna Email Test",
    "text": "Testing Resend integration."
})

print(response)