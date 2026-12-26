from google import genai

client = genai.Client()

response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents="Give me 3 fun hackathon project ideas for students in one sentence each.",
)
