import os
from dotenv import load_dotenv


# loads the environment variables from the .env file in the project root
load_dotenv()

# uses .get() to set an empty string as default and avoid KeyError
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
os.environ["MYSQL_PASSWORD"] = MYSQL_PASSWORD
import main_runner

def validate_chatbot_response(response_text: str):
    # call the main_runner function directly with the LLM text
    results = main_runner.run_main_runner_validation(response_text)
    return results