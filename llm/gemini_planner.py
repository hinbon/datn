import os
import json
import re
from google import genai


# Kiểm tra biến môi trường
if "GEMINI_API_KEY" not in os.environ:
    print("LỖI: Chưa tìm thấy API Key.")
    print("Vui lòng chạy lệnh: export GEMINI_API_KEY='AIza...'")
    exit()

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

def parse_gemini_response(raw_response_text):
    """
    Chuyển đổi text thô từ Gemini thành Python List chuẩn.
    Xử lý các trường hợp Gemini bọc code trong ```json ... ```
    """
    try:
        # Bước 1: Dùng Regex để loại bỏ Markdown code blocks
        match = re.search(r"```(?:json)?(.*?)```", raw_response_text, re.DOTALL)
        if match:
            clean_text = match.group(1).strip()
        else:
            clean_text = raw_response_text.strip()

        # Bước 2: Parse chuỗi thành Python Object
        data = json.loads(clean_text)

        # Bước 3: Chuẩn hóa thành List
        if isinstance(data, list):
            return data
        
        # Xử lý trường hợp trả về Dict {"plan": [...]}
        if isinstance(data, dict):
            for key in ["plan", "steps", "actions", "result"]:
                if key in data and isinstance(data[key], list):
                    return data[key]
            return [data] # Trả về list chứa dict đó

        return []

    except json.JSONDecodeError as e:
        print(f"Lỗi cú pháp JSON từ Gemini: {e}")
        return []
    except Exception as e:
        print(f"Lỗi parse không xác định: {e}")
        return []

# Định nghĩa action space chính xác cho RoboTHOR
sys_instruction = """
ROLE: You are an expert Task Planner for a RoboTHOR robot.
GOAL: Decompose user instructions into a sequence of atomic actions.

VALID ACTIONS (Only use these):
- Navigation: MoveTo, RotateLeft, RotateRight, LookUp, LookDown
- Manipulation: PickupObject, PutObject, OpenObject, CloseObject, ToggleOn, ToggleOff
- Searching: FindObject

OUTPUT FORMAT:
Return ONLY a raw JSON list. Each item is a dict with:
- "step": integer
- "action": string (Must be in Valid Actions)
- "object": string (Target object name, e.g., "Apple", "Fridge"). If action involves no object, use null.

RULES:
1. Always 'FindObject' before 'MoveTo'.
2. Always 'MoveTo' before 'PickupObject' or 'OpenObject'.
3. You must 'OpenObject' a container (Fridge, Drawer) before putting things in ('PutObject').
"""

### KHỞI TẠO MODEL
def get_plan(user_instruction, memory_context="", scene_objects=[]):
    objects_str = ", ".join(scene_objects) if scene_objects else "Unknown"
    prompt = f"""
    AVAILABLE OBJECTS IN SCENE: {objects_str}
    MEMORY LOGS: {memory_context}
    USER INSTRUCTION: "{user_instruction}"
    CONSTRAINT: Only interact with objects listed in AVAILABLE OBJECTS.
    """

    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash-lite',          
            contents=prompt,
            config={
                'system_instruction': sys_instruction,
                'response_mime_type': 'application/json',
            }
        )
        # Parse kết quả
        plan_list = parse_gemini_response(response.text)  
        log_filename = "last_plan_debug.json"
        with open(log_filename, "w", encoding="utf-8") as f:
            json.dump(plan_list, f, indent=2, ensure_ascii=False)
        print(f"Đã lưu bản sao kế hoạch vào: {log_filename}")

        return plan_list
        
    except Exception as e:
        print(f"Lỗi khi gọi Gemini: {e}")
        return []

### TEST
# if __name__ == "__main__":
#     print("\nBẮT ĐẦU LẬP KẾ HOẠCH")
    
#     # Input giả lập
#     instruction = "Pick up the pot and put on the stoveburner"
    
#     # Giả lập bộ nhớ (Context từ các bước trước)
#     memory = "Agent observed Pot at (-1.58, 1.31,-1.58). Agent is holding nothing."
    
#     # Giả lập danh sách vật thể (Metadata từ RoboTHOR)
#     visible_objects = ["Cabinet", "CounterTop", "Egg", "Pot", "Potato", "Sink", "StoveBurner"]
    
#     # Gọi hàm
#     plan = get_plan(instruction, memory_context=memory, scene_objects=visible_objects)
    
#     # In kết quả
#     if plan:
#         print(f"\nLệnh: {instruction}")
#         print("\nPlan:", json.dumps(plan, separators=(', ', ': ')))
#     else:
#         print("Không lập được kế hoạch.")