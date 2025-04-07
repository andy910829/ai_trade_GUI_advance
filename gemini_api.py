import os
import google.generativeai as palm
import json
import re
from datetime import datetime, timedelta
from prompt_v3 import Prompt
from pprint import pprint

class AskGeminiAPI:
    def __init__(self):
        self.api_key = os.getenv("gemini_api_key")
        self.models = {
            'gemini-2.0-flash': {
                'name': 'Gemini 2.0 Flash',
                'daily_limit': 60,
                'current_requests': 0,
                'last_reset': datetime.now()
            },
            'gemini-2.0-flash-lite': {
                'name': 'Gemini 2.0 Flash Lite',
                'daily_limit': 60,
                'current_requests': 0,
                'last_reset': datetime.now()
            }
        }
        self.current_model = 'gemini-2.0-flash'
        self._check_and_reset_limits()

    def _check_and_reset_limits(self):
        """檢查並重置使用限制"""
        now = datetime.now()
        for model_id, config in self.models.items():
            if (now - config['last_reset']).total_seconds() >= 60:  # 每分鐘重置
                config['current_requests'] = 0
                config['last_reset'] = now

    def get_available_models(self):
        """獲取可用模型列表"""
        return self.models

    def get_current_model(self):
        """獲取當前使用的模型"""
        return self.current_model

    def set_model(self, model_id):
        """設置當前使用的模型"""
        if model_id in self.models:
            self.current_model = model_id
            return True
        return False

    def get_model_usage(self):
        """獲取當前模型的使用情況"""
        self._check_and_reset_limits()
        model_config = self.models[self.current_model]
        return {
            'name': model_config['name'],
            'daily_limit': model_config['daily_limit'],
            'current_requests': model_config['current_requests'],
            'remaining': model_config['daily_limit'] - model_config['current_requests'],
            'reset_time': model_config['last_reset'] + timedelta(minutes=1)
        }

    def ask(self, prompt):
        """向AI模型發送請求"""
        self._check_and_reset_limits()
        palm.configure(api_key=self.api_key)
        
        # 檢查當前模型是否達到限制
        model_config = self.models[self.current_model]
        if model_config['current_requests'] >= model_config['daily_limit']:
            # 嘗試切換到其他可用模型
            for model_id, config in self.models.items():
                if model_id != self.current_model and config['current_requests'] < config['daily_limit']:
                    print(f"模型 {self.current_model} 達到限制，切換至 {model_id}")
                    self.current_model = model_id
                    model_config = config
                    break
            else:
                raise Exception("所有模型都已達到使用限制")

        try:
            model = palm.GenerativeModel(self.current_model)
            response = model.generate_content(prompt)
            # 更新使用次數
            model_config['current_requests'] += 1
            print(f"Gemini 回覆內容: {response.text}")
            return self.parse_response(response.text)
        except Exception as e:
            print(f"模型 {self.current_model} 發生錯誤: {str(e)}")
            # 如果當前模型失敗，嘗試其他模型
            for model_id, config in self.models.items():
                if model_id != self.current_model:
                    try:
                        print(f"嘗試使用備用模型 {model_id}")
                        model = palm.GenerativeModel(model_id)
                        response = model.generate_content(prompt)
                        self.current_model = model_id
                        config['current_requests'] += 1
                        return self.parse_response(response.text)
                    except:
                        continue
            raise Exception("所有模型都無法正常響應")

    def parse_response(self, response_text):
        """解析AI模型的回應"""
        json_match = re.search(r'({.*?})', response_text, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
            cleaned_json_str = json_str.replace('\n', '').replace('\r', '')
            return json.loads(cleaned_json_str)
        raise ValueError("無法解析AI回應")

if __name__ == '__main__':
    gemini = AskGeminiAPI()
    prompt = Prompt()
    gemini.ask(prompt.get_prompt_for_stop_loss_or_take_profit())

