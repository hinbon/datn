import os
import json
import base64
from io import BytesIO
from google import genai  
from PIL import Image
from ai2thor.controller import Controller
import time

# Kiểm tra biến môi trường
if "GEMINI_API_KEY" not in os.environ:
    print("LỖI: Chưa tìm thấy API Key.")
    print("Vui lòng chạy lệnh: export GEMINI_API_KEY='AIza...'")
    exit()

# Khởi tạo client
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# System instruction
SYS_INSTRUCTION = """
You are the perception module for an Embodied AI agent in AI2-THOR. Your task is to analyze the provided RGB image and determine if the target object is present.

CRITICAL RULES:
1. Return ONLY a valid JSON matching the structure below. DO NOT add any conversational text.
2. WARNING: Absolutely DO NOT hallucinate or imagine objects that are not clearly visible. 
3. If you are not 100% certain about the target object's presence, you MUST set "target_visible": false.

VISUAL DICTIONARY & EDGE CASES:
- Flat Objects: Pay extremely close attention to flat, dark objects lying on surfaces (e.g., Plates, Spatulas, Knives, Forks). Do not ignore them or mistake them for shadows or placemats. 
- A "Plate" is often a flat, dark gray/black circular object lying directly on the countertop. 
- Pot vs Bowl: A "Pot" is large and metallic (often with handles). A "Bowl" is smaller and usually ceramic or dark. Do not confuse them.

{
    "visible_objects": ["Apple", "Fridge", "Countertop"], // list of max 5 clearly visible objects
    "target_visible": true, // true ONLY if you are 100% certain the target is present
    "target_direction": "front", // "front", "left", "right", "back", or "none"
    "target_distance": "near" // "near" (within reach), "medium", "far", or "none"
}
"""
def check_environment(image, target_object: str) -> dict:
    """
    Hàm check_environment: Gửi image cho Gemini để analyze → trả hint JSON.
    - image: numpy array RGB từ event.frame
    - target_object: str, e.g., "Apple"
    """
    # Chuyển image sang base64
    img = Image.fromarray(image)
    buffered = BytesIO()
    img.save(buffered, format="JPEG")
    img_base64 = base64.b64encode(buffered.getvalue()).decode('utf-8')
    #print("Độ dài base64:", len(img_base64))  

    img.save("debug_frame.jpg")
    #print("Frame đã lưu thành debug_frame.jpg.")

    # Tạo prompt với target
    prompt = f"""{SYS_INSTRUCTION}
                Target object: {target_object}
                Hãy phân tích ảnh và trả về JSON theo đúng cấu trúc.
                """
    # Gửi cho Gemini
    try:
        time.sleep(0.5)
        response = client.models.generate_content(
            model="gemini-2.5-flash-lite",
            contents=[
                {"role": "user", "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": "image/jpeg",
                            "data": img_base64
                        }
                    }
                ]}
            ],
            config={
                "temperature": 0.0, #làm cho đầu ra gần như xác định (deterministic), giảm ngẫu nhiên.
                "response_mime_type": "application/json" #yêu cầu Gemini trả về kết quả đúng định dạng JSON
            }
        )
        #print(response.usage_metadata)
        #print("Tổng token:", response.usage_metadata.total_token_count)
        hint = json.loads(response.text)
        print("Hint từ Gemini:", json.dumps(hint, separators=(', ', ': ')))
        return hint
    except Exception as e:
        print(f"Lỗi: {e}")
        return {"visible_objects": [], "target_visible": False, "target_direction": "none", "target_distance": "none"}

# # Test check_environment
# if __name__ == "__main__":
#     # Khởi tạo simulator
#     controller = Controller(
#         visibilityDistance=2.5,
#         scene="FloorPlan3",
#         width=300,
#         height=300,
#         fieldOfView=60,
#         gridSize=0.25,
#         movementGaussianSigma=0.000, #0.005
#         rotateStepDegrees=90,
#         rotateGaussianSigma=0.0, #0.5
#         renderDepthImage=False,
#         renderInstanceSegmentation=False
#     )
    
#     # Lấy frame sau action (để có view khác nhau)
#     event = controller.step(action="MoveAhead")
#     image = event.frame  # Đây là input cho hàm
    
#     # Chọn target (thay đổi để test)
#     target_object = "Pot"
    
#     # Gọi hàm
#     hint = check_environment(image, target_object)
    
#     # Đóng simulator
#     controller.stop()