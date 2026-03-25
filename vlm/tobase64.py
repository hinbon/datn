import base64
from io import BytesIO
from PIL import Image
from ai2thor.controller import Controller

controller = Controller(
    scene="FloorPlan3",  
    agentMode="default",         
    visibilityDistance=1.5,
    width=300,                   # Kích thước frame nhỏ để base64 không quá dài
    height=300
)

# Thực hiện một action để có event (hoặc dùng controller.last_event)
event = controller.step(action="LookDown")  

# Lấy frame từ event (numpy array RGB)
frame = event.frame  # Shape: (300, 300, 3)

# Chuyển numpy array sang PIL Image
img = Image.fromarray(frame)

# Save image vào buffer binary (BytesIO) với format JPEG
buffered = BytesIO()
img.save(buffered, format="JPEG")

# Chuyển buffer sang base64 string
base64_str = base64.b64encode(buffered.getvalue()).decode('utf-8')

print("Độ dài base64:", len(base64_str))  

img.save("debug_frame.jpg")
print("Frame đã lưu thành debug_frame.jpg.")

controller.stop()