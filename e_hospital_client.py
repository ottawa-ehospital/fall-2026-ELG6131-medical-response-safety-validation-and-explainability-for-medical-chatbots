"""
e_hospital_client.py

Handles the communication with the e-hospital API to retrieve patient data based on username or ID.
"""

import requests

BASE_URL = "https://aetab8pjmb.us-east-1.awsapprunner.com"

def fetch_patient_data(username_or_id):
    """
    Query the e-hospital API to retrieve patient data based on username or ID.
    """
    url = f"{BASE_URL}/sql/select"
    
    # use a parameterized query to prevent SQL injection
    payload = {
        "sql": """
            SELECT patient_id, name, dob, gender, contact_info 
            FROM DEV01.patients_registration 
            WHERE name LIKE :query OR contact_info LIKE :query 
            LIMIT 1
        """,
        "replacements": {
            "query": f"%{username_or_id}%"
        }
    }
    
    try:
        response = requests.post(url, json=payload, timeout=5)
        if response.status_code == 200:
            result = response.json()
            data = result.get("data", [])
            if data:
                return data[0]   
    except Exception as e:
        print(f"[E-HOSPITAL API ERROR]: {e}")
        
    return None