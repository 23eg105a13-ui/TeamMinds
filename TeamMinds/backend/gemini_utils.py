import os
import json
import google.generativeai as genai
from google.api_core import exceptions
import logging

logger = logging.getLogger(__name__)

async def call_gemini(prompt: str, service_type: str, response_mime_type: str = "application/json"):
    """
    Centralized Gemini API caller with fallback/simulation mode.
    service_type: One of 'Review', 'Rewrite', 'Test', 'Translate', 'Validation'
    """
    api_key = os.getenv("GEMINI_API_KEY")
    
    if not api_key:
        logger.warning(f"GEMINI_API_KEY NOT SET. Falling back to simulation mode for {service_type}.")
        return get_simulation_data(service_type, prompt)

    try:
        print(f"DEBUG: Calling Gemini for {service_type}...")
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-2.0-flash")
        
        response = model.generate_content(
            prompt,
            generation_config=genai.types.GenerationConfig(
                response_mime_type=response_mime_type,
            ),
        )
        
        # Check if response actually has valid text (Gemini sometimes returns empty on safety/quota errors if not caught by exception)
        try:
            text_result = response.text
            if not text_result:
                raise ValueError("Empty response from Gemini")
            
            if response_mime_type == "application/json":
                return json.loads(text_result)
            return text_result
        except Exception as inner_e:
            print(f"DEBUG: Error accessing response text: {str(inner_e)}. Falling back.")
            return get_simulation_data(service_type, prompt)

    except Exception as e:
        print(f"DEBUG: Gemini API Error ({type(e).__name__}): {str(e)}. Switching to Simulation Mode.")
        logger.error(f"Gemini API Error: {str(e)}")
        return get_simulation_data(service_type, prompt)

def get_simulation_data(service_type: str, prompt: str):
    """
    Provides high-quality simulated data for different services when API fails.
    """
    if service_type == "Review":
        return {
            "critical_issues": ["Simulated: Potential race condition in async flow", "Simulated: Large memory allocation without limit"],
            "high_issues": ["Simulated: Missing input validation for user parameters"],
            "medium_issues": ["Simulated: Redundant computation in loop", "Simulated: Function length exceeds 50 lines"],
            "low_issues": ["Simulated: Use f-strings for better readability", "Simulated: Missing type hints"],
            "improvement_summary": "Analysis produced in Simulation Mode due to API quota limits. The code appears functional but could benefit from stricter validation and performance tuning.",
            "confidence_score": 0.85,
            "security_score": 0.70,
            "performance_score": 0.65,
            "quality_score": 0.75,
            "time_complexity": "O(N log N)",
            "space_complexity": "O(N)",
            "resource_impact": "Moderate (Simulated)",
            "suggested_challenges": [
                {"name": "Valid Anagram", "link": "https://leetcode.com/problems/valid-anagram/", "platform": "LeetCode"},
                {"name": "Two Sum", "link": "https://leetcode.com/problems/two-sum/", "platform": "LeetCode"}
            ]
        }
    
    elif service_type == "Rewrite":
        return {
            "rewritten_code": "# Optimized version (Simulation Mode)\n" + "import math\n\ndef optimized_func(data):\n    # Using list comprehension for performance\n    return [math.sqrt(x) for x in data if x > 0]",
            "explanation": "Simulated optimization: Replaced manual loop with list comprehension and added math imports correctly.",
            "performance_gain": "+35% (Simulated)",
            "confidence_score": 0.9
        }
    
    elif service_type == "Test":
        return {
            "tests": [
                {
                    "name": "Simulated Test Case 1",
                    "description": "Verify handling of empty inputs",
                    "input": "[]",
                    "expected": "None/Error",
                    "platform_suggestion": "LeetCode: Array handling"
                },
                {
                    "name": "Simulated Test Case 2",
                    "description": "Verify processing of large datasets",
                    "input": "[1...10000]",
                    "expected": "Correct sum/count",
                    "platform_suggestion": "CodeChef: Performance tests"
                }
            ]
        }
    
    elif service_type == "Validation":
        return {
            "tests": [
                {"test_name": "Basic Functionality (Simulated)", "test_code": "assert func(5) == 25", "original_status": "PASS", "rewritten_status": "PASS"},
                {"test_name": "Boundary Test (Simulated)", "test_code": "assert func(0) == 0", "original_status": "PASS", "rewritten_status": "PASS"}
            ],
            "security_boost": "+20%",
            "performance_boost": "+15%",
            "reliability_score": "95%",
            "suggested_challenges": []
        }
    
    elif service_type == "Translate":
        return {
            "translated_code": "# Simulated translation\nprint('Hello from Simulation Mode')",
            "explanation": "Simulated translation provided because API is currently unavailable."
        }
    
    elif service_type == "GitHub":
        return {
            "health_score": 85,
            "security_score": 75,
            "performance_score": 80,
            "maintainability_score": 90,
            "summary": "Simulated analysis: This project appears to be a well-structured web application with clear separation of concerns.",
            "code_analysis": "The repository contains common patterns for FastAPI and React integration. (Simulation Mode active)",
            "project_suggestions": ["Add more comprehensive documentation", "Enhance error handling in async services"],
            "feature_ideas": ["Real-time collaboration", "Advanced analytics dashboard"]
        }
    
    return {"error": "Unknown service type in simulation mode", "service": service_type}
