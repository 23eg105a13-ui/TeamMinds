import google.generativeai as genai
import os
from dotenv import load_dotenv

def test_key():
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY not found in environment.")
        return
    
    print(f"Testing key: {api_key[:10]}...")
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-2.0-flash")
    
    try:
        response = model.generate_content("Say Ready")
        print(f"SUCCESS! Response: {response.text}")
    except Exception as e:
        print(f"FAILURE: {str(e)}")

if __name__ == "__main__":
    test_key()
