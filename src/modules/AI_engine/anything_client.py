import os
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

class AnythingClient:

    def __init__(self, anything_host_url = None, workspace_slug = None, timeout = 120):

        self.anything_host_url = 'https://extras-unsaddle-nutmeg.ngrok-free.dev/api/v1'.rstrip('/')
        self.workspace_slug = "codely"
        self.timeout = timeout
        self._headers = {
            'accept': 'application/json',
            'Content-type': 'application/json',
#            'Authorization': f'Bearer {os.environ["ANYTHINGLLM_API_KEY"] or "x"}' 
        }

    def get_connection(self):

        try:
            req = requests.get(f'{self.anything_host_url}/auth', headers = self._headers, timeout = 20)
            return req.status_code == 200
        except requests.RequestException:
            return False

    def send_prompt(self, message: str, mode: str, session_id: str):
            
            payload = {'message': message, 'mode': mode}
            if session_id:
                payload['sessionId'] = session_id

            req = requests.post(
                f'{self.anything_host_url}/workspace/{self.workspace_slug}/chat',
                headers = self._headers,
                json = payload,
                timeout = self.timeout
            )
            req.raise_for_status()
            return req.json()