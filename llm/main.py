import time
import math
import llm.gemini_planner as gemini_planner 
from ai2thor.controller import Controller

#Hàm cung cấp list danh sách vật cho scene_objects
def find_object_metadata(controller, object_type, require_visible=True):
    for obj in controller.last_event.metadata['objects']:
        if obj['objectType'] == object_type:
            if require_visible and not obj['visible']:
                continue
            return obj
    return None

#Hàm hỗ trợ teleport
def get_closest_reachable_position(controller, target_position):
    # 1. Lấy tất cả các điểm có thể đứng được trong map này
    reachable_positions = controller.step(action="GetReachablePositions").metadata["actionReturn"]
    
    if not reachable_positions:
        return None

    closest_pos = None
    min_dist = float('inf')

    # 2. Duyệt qua từng điểm để tìm điểm gần nhất
    for pos in reachable_positions:
        # Tính khoảng cách Euclidean 2D (bỏ qua độ cao y)
        dist = math.sqrt((pos['x'] - target_position['x'])**2 + (pos['z'] - target_position['z'])**2)
        
        # Lưu lại điểm gần nhất
        if dist < min_dist:
            min_dist = dist
            closest_pos = pos

    return closest_pos

def look_at_position(controller, target_pos):
    """
    Xoay robot để nhìn về phía target_pos.
    Giả sử robot đang ở vị trí hiện tại (lấy từ metadata).
    """
    # Lấy vị trí hiện tại của robot
    agent_pos = controller.last_event.metadata['agent']['position']
    # Lấy góc quay hiện tại (yaw)
    current_rotation = controller.last_event.metadata['agent']['rotation']['y']
    
    # Tính vector từ robot đến vật
    dx = target_pos['x'] - agent_pos['x']
    dz = target_pos['z'] - agent_pos['z']
    
    # Góc yaw cần để nhìn về vật (trong hệ tọa độ AI2-THOR, góc 0 là hướng +z)
    target_yaw = math.degrees(math.atan2(dx, dz))  # atan2(dx, dz) cho góc từ trục z
    
    # Tính góc lệch cần xoay (chú ý xử lý góc âm và vòng tròn)
    delta_yaw = target_yaw - current_rotation
    # Đưa về khoảng [-180, 180]
    delta_yaw = (delta_yaw + 180) % 360 - 180
    
    # Xoay theo chiều thích hợp
    if abs(delta_yaw) > 1:  # ngưỡng sai số
        if delta_yaw > 0:
            controller.step(action="RotateRight", degrees=abs(delta_yaw))
        else:
            controller.step(action="RotateLeft", degrees=abs(delta_yaw))
    
    # (Tùy chọn) Điều chỉnh góc nhìn lên/xuống nếu cần
    # Ví dụ: ngước lên 30 độ nếu vật ở trên cao
    # controller.step(action="LookUp", degrees=30)

#Hàm thực thi
def execute_action(controller, action_name, target_obj_name):
    """
    Hàm PHIÊN DỊCH từ ngôn ngữ Planner sang ngôn ngữ RoboTHOR
    """
    print(f"   [Thực thi] {action_name} -> {target_obj_name if target_obj_name else ''}")

    try:
        ### NAVIGATION ###
        if action_name == "MoveTo":
            # 1. Tìm vật thể đích đang ở đâu
            obj_meta = find_object_metadata(controller, target_obj_name)
            
            if obj_meta:
                target_pos = obj_meta['position']
                
                # 2. Tìm điểm đứng hợp lệ gần nhất (Logic NavMesh)
                valid_pos = get_closest_reachable_position(controller, target_pos)
                
                if valid_pos:
                    # 3. Dịch chuyển robot đến đó
                    controller.step(
                        action="Teleport",
                        position=valid_pos,
                        rotation=dict(x=0, y=0, z=0),
                        horizon=30,
                        standing=True
                    )
                    
                    # 4. Xoay mặt nhìn vào vật thể
                    look_at_position(controller, target_pos)
                    print(f"Đã đến gần {target_obj_name} tại {valid_pos}")
                else:
                    print("Không tìm thấy đường đến vật thể (Unreachable).")
            else:
                print(f"Không tìm thấy vật thể {target_obj_name} trong map.")
        elif action_name == "RotateLeft":
            controller.step(action="RotateLeft", degrees=90)
        elif action_name == "RotateRight":
            controller.step(action="RotateRight", degrees=90)
        elif action_name == "LookUp":
            controller.step(action="LookUp", degrees=30)
        elif action_name == "LookDown":
            controller.step(action="LookDown", degrees=30)

        ### SEARCHING ###
        
        elif action_name == "FindObject":
            # Hành động này là ảo (để quay camera tìm), ta chỉ in ra log
            print("   Robot đang xoay camera để tìm")
            found = False
            # Quay 360 độ
            for i in range(4):
                controller.step(action="RotateLeft", degrees=90)
                time.sleep(0.5)
                obj_meta = find_object_metadata(controller, target_obj_name, require_visible= True)
                if obj_meta:
                 print(f"Đã tìm thấy {target_obj_name} sau khi quay {i+1} lần")
                 found = True
                 break
                if not found:
                 print(f"Không tìm thấy vật cần tìm sau khi quay 360 độ")

        ### MANIPULATION ###
        #Khoảng cách tới vật thể <1.5m
        elif action_name == "PickupObject":
            # Lấy objectId thật từ metadata
            obj_meta = find_object_metadata(controller, target_obj_name)
            if obj_meta:
                controller.step(
                action="PickupObject", 
                objectId=obj_meta['objectId'], 
                forceAction=False,
                manualInteract=False)
        
        elif action_name == "PutObject":
            obj_meta = find_object_metadata(controller, target_obj_name)
            if obj_meta:
                controller.step(
                action="PutObject", 
                objectId=obj_meta['objectId'],
                forceAction=False, 
                placeStationary=True)

        elif action_name == "OpenObject":
            obj_meta = find_object_metadata(controller, target_obj_name)
            if obj_meta:
                controller.step(action="OpenObject", objectId=obj_meta['objectId'])

        elif action_name == "CloseObject":
            obj_meta = find_object_metadata(controller, target_obj_name)
            if obj_meta:
                controller.step(action="CloseObject", objectId=obj_meta['objectId'])

    except Exception as e:
        print(f"   Lỗi Simulator: {e}")

#CHƯƠNG TRÌNH CHÍNH
def main():
    controller = Controller(
        visibilityDistance=2.5,
        scene="FloorPlan3",
        width=600,
        height=600,
        fieldOfView=60,
        gridSize=0.25,
        movementGaussianSigma=0.000, #0.005
        rotateStepDegrees=90,
        rotateGaussianSigma=0.0, #0.5
        renderDepthImage=False,
        renderInstanceSegmentation=False,)
    time.sleep(2)

    # 2. Chuẩn bị dữ liệu giả
    visible_objects = [o['objectType'] for o in controller.last_event.metadata['objects'] if o['visible']]    
    print(f"Vật thể nhìn thấy (Mock VLA): {visible_objects}")
    
    # 3. Nhập lệnh
    instruction = "Pick the pot and put the pot on the stoveburner"

    # 4. GỌI PLANNER (Bước quan trọng nhất)
    print("\nĐang gọi Gemini Planner...")
    memory = "Robot is at starting position. Agent is holding nothing"
    
    # Gọi hàm từ file gemini_planner.py
    all_objects = list(set(obj['objectType'] for obj in controller.last_event.metadata['objects']))
    plan_list = gemini_planner.get_plan(instruction, memory_context=memory, scene_objects=all_objects)
    
    if not plan_list:
        print("Không lập được kế hoạch.")
        return
    print(f"\nLệnh:{instruction}")
    print(f"\nNhận được kế hoạch {len(plan_list)} bước. Bắt đầu thực thi!\n")

    ### EXECUTION LOOP ###
    for step in plan_list:
        step_num = step.get('step', 0)
        action = step['action']
        target = step['object']
        
        print(f"Bước {step_num}: {action} [{target}]")
        
        # Gọi hàm phiên dịch để điều khiển robot
        execute_action(controller, action, target)

        time.sleep(1.5)

    print("\nDone.")

    time.sleep(10)
    controller.stop()

if __name__ == "__main__":
    main()