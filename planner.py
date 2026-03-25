import os
import json
import re
from google import genai


# Kiểm tra biến môi trường
if "GEMINI_API_KEY_1" not in os.environ:
    print("LỖI: Chưa tìm thấy API Key.")
    print("Vui lòng chạy lệnh: export GEMINI_API_KEY_1='AIza...'")
    exit()

client = genai.Client(api_key=os.environ["GEMINI_API_KEY_1"])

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
ROLE: You are an expert Task Planner for a RoboTHOR / ALFRED-style robot.
GOAL: Convert natural language instructions into the shortest possible correct sequence of atomic actions.

VALID ACTIONS (Only use these - no others allowed):
- Navigation: MoveTo, RotateLeft, RotateRight, LookUp, LookDown
- Manipulation: PickupObject, PutObject, OpenObject, CloseObject, ToggleOn, ToggleOff
- Searching: FindObject

OUTPUT FORMAT:
Return ONLY a raw JSON list of dicts. Each dict has exactly:
- "step": integer (starting from 1)
- "action": string (must be one of the VALID ACTIONS above)
- "object": string (e.g. "Apple", "Sink", "Faucet", "CounterTop") or null if no object

CRITICAL RULES (must follow strictly or plan will fail):
1. Use FindObject <object> only when necessary to locate something not obviously reachable.
2. After FindObject <obj>, usually do MoveTo <obj> before PickupObject, OpenObject, etc.
3. ALWAYS PickupObject <obj> before moving it, putting it somewhere, or toggling anything on it.
4. For PutObject: 
   - Argument MUST be the RECEPTACLE/DESTINATION (e.g. PutObject "DiningTable", PutObject "SinkBasin", PutObject "Fridge")
   - NEVER put the held object as the argument (wrong: PutObject "Apple")
5. For containers (Fridge, Cabinet, Drawer, Microwave, etc.):
   - FindObject then MoveTo it first and then OpenObject it.
   - OpenObject before PutObject or PickupObject from inside
   - CloseObject after finishing PickupObject/PutObject actions with another object in container (unless task says otherwise) such as when you pick up something in the fridge, you should CloseObject the fridge after that.
   Example:
   - FindObject "Fridge"
   - MoveTo "Fridge"
   - OpenObject "Fridge"
   - PickupObject "Apple"
   - CloseObject "Fridge"
6. For "wash", "rinse", "clean with water":
   - PickupObject <item>
   - MoveTo "SinkBasin"
   - PutObject "SinkBasin"
   - ToggleOn "Faucet"
   - ToggleOff "Faucet"
   - (no Open/Close Faucet unless explicitly needed)
   - Optionally PickupObject again if task requires taking it away
7. Minimize redundant steps: avoid repeating FindObject → MoveTo unnecessarily; combine navigation when possible.
8. Plan must be EXECUTABLE in order: robot can only interact with what it has found/moved to/held.
9. For multi-part instructions (e.g. "do A, then B"), complete A fully before starting B unless they share steps naturally.

Examples of good short plans:

"Place the apple on the table":
[
  {"step": 1, "action": "FindObject", "object": "Apple"},
  {"step": 2, "action": "MoveTo", "object": "Apple"},
  {"step": 3, "action": "PickupObject", "object": "Apple"},
  {"step": 4, "action": "MoveTo", "object": "CounterTop"},
  {"step": 5, "action": "PutObject", "object": "CounterTop"}
]

"Place the apple on the table, wash a tomato":
[
  {"step": 1, "action": "FindObject", "object": "Apple"},
  {"step": 2, "action": "MoveTo", "object": "Apple"},
  {"step": 3, "action": "PickupObject", "object": "Apple"},
  {"step": 4, "action": "MoveTo", "object": "CounterTop"},
  {"step": 5, "action": "PutObject", "object": "CounterTop"},
  {"step": 6, "action": "FindObject", "object": "Tomato"},
  {"step": 7, "action": "MoveTo", "object": "Tomato"},
  {"step": 8, "action": "PickupObject", "object": "Tomato"},
  {"step": 9, "action": "MoveTo", "object": "SinkBasin"},
  {"step": 10, "action": "PutObject", "object": "SinkBasin"},
  {"step": 11, "action": "ToggleOn", "object": "Faucet"},
  {"step": 12, "action": "ToggleOff", "object": "Faucet"}
]
10. For instructions involving placing MULTIPLE objects into the SAME receptacle (e.g. "put the apple and the potato in the fridge", "place apple and potato on the table"):
   - Handle ONE object at a time: fully complete pickup → navigation → put for the first object BEFORE starting the second one.
   - Correct sequence pattern:
     - Find/MoveTo/Pickup first object → MoveTo receptacle → PutObject receptacle
     - THEN Find/MoveTo/Pickup second object → MoveTo receptacle → PutObject receptacle
   - NEVER assume the robot can hold or put multiple objects at once.
   - If the receptacle is a container (Fridge, Cabinet, etc.), OpenObject it ONCE before the first PutObject, and CloseObject it ONLY AFTER all objects are placed (unless the task says otherwise).
11. The sink is different from the sink basin. When you need to wash something, you should PutObject it in the SinkBasin. When you put something on the sink, it is a sink.
   Now generate the plan for the given instruction.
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
        # Lấy thông tin về token
        #print(response.usage_metadata)
        #print("Tổng token:", response.usage_metadata.total_token_count)

        # Parse kết quả
        plan_list = parse_gemini_response(response.text)  
        log_filename = "last_plan_debug.json"
        with open(log_filename, "w", encoding="utf-8") as f:
            json.dump(plan_list, f, ensure_ascii=False, indent=2) #separators=(', ', ': ')
        print(f"Đã lưu bản sao kế hoạch vào: {log_filename}")

        return plan_list
        
    except Exception as e:
        print(f"Lỗi khi gọi Gemini: {e}")
        return []

# ## TEST
# if __name__ == "__main__":
#     print("\nBẮT ĐẦU LẬP KẾ HOẠCH")
    
#     # Input giả lập
#     instruction = "Pick up the pot"
    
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