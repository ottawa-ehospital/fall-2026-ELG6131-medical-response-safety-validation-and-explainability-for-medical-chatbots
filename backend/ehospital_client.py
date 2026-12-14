import requests

E_HOSPITAL_BASE_URL = "https://aetab8pjmb.us-east-1.awsapprunner.com"

def fetch_e_hospital_patient_data(username: str):
    """
    Question the e-hospital database using the secure /sql/select endpoint to retrieve the patient's clinical and demographic information.
    """
    url = f"{E_HOSPITAL_BASE_URL}/sql/select"
    payload = {
        "sql": """
            SELECT patient_id, name, dob, gender, contact_info 
            FROM DEV01.patients_registration 
            WHERE name LIKE :query OR contact_info LIKE :query 
            LIMIT 1
        """,
        "replacements": {
            "query": f"%{username}%"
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