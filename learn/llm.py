from dotenv import load_dotenv
from google import genai

load_dotenv()
client = genai.Client()

response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents="In one sentence, what is a waiting period in health insurance?"
)
print(response.text)