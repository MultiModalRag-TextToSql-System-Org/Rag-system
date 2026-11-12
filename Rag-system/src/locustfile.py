from locust import HttpUser, task, between
import random

class MiniRagUser(HttpUser):
    # المستخدم هيستنى من 1 لـ 3 ثواني بين كل طلب وطلب
    wait_time = between(1, 3)

    def on_start(self):
        self.project_id = 1
        # تأكد إن ده نفس الـ file_id بتاع الـ PDF بتاعك
        self.file_id = "o5mwoejzl0z0_law1311948.pdf" 

    @task(3) # 75% من الطلبات هتكون RAG
    def test_rag_answer(self):
        payload = {
            "text": "ما هي القاعدة العامة للمسؤولية عن الفعل الضار؟",
            "limit": 5,
            "file_id": self.file_id
        }
        
        with self.client.post(
            f"/api/v1/nlp/index/answer/{self.project_id}", 
            json=payload, 
            catch_response=True 
        ) as response:
            if response.status_code == 200:
                response.success()
            elif response.status_code == 429:
                response.failure("OpenAI Rate Limit Hit (429)")
            else:
                response.failure(f"RAG Error: {response.status_code} - {response.text}")

    @task(1) # 25% من الطلبات هتكون SQL
    def test_sql_query(self):
        payload = {
            "provider": "sqlite",
            "database_url": "excel://1",
            "question": "كم عدد الموظفين في الشركة؟",
            "max_rows": 100,
            "max_retries": 2
        }

        with self.client.post(
            "/sql/query", 
            json=payload, 
            catch_response=True
        ) as response:
            if response.status_code == 200:
                response.success()
            elif response.status_code == 429:
                response.failure("OpenAI Rate Limit Hit (429)")
            else:
                response.failure(f"SQL Error: {response.status_code} - {response.text}")







#locust -f locustfile.py --host=http://localhost:8000
#http://localhost:8089