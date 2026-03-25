import base64
from io import BytesIO
import time
from PIL import Image
import os
import math
import planner as planner 
import vlm
from ai2thor.controller import Controller


#Hàm cung cấp list danh sách vật cho scene_objects
def find_object_metadata(controller, object_type, require_visible=True):
    if object_type is None:
        return None
    obj_type_norm = object_type.strip().lower()
    objects = controller.last_event.metadata.get('objects', [])

    # 1) Exact case-insensitive match on objectType
    for obj in objects:
        candidate = obj.get('objectType', '')
        if candidate and candidate.strip().lower() == obj_type_norm:
            if require_visible and not obj.get('visible', False):
                continue
            return obj

    # 2) Substring match (handles variants like 'Apple|0', different naming)
    for obj in objects:
        candidate = obj.get('objectType', '')
        if candidate and obj_type_norm in candidate.strip().lower():
            if require_visible and not obj.get('visible', False):
                continue
            return obj

    # 3) As a last resort, return first visible object whose name contains the token
    if not require_visible:
        for obj in objects:
            candidate = obj.get('objectType', '')
            if candidate and obj_type_norm in candidate.strip().lower():
                return obj

    return None



def move_to_target_vla(controller, target_obj_name, max_steps=50, near_threshold=1.5):
    step_count = 0
    reached = False

    while step_count < max_steps:
        frame = controller.last_event.frame
        hint = vlm.check_environment(frame, target_obj_name)

        if hint.get("target_visible"):
            # Lấy metadata của object (yêu cầu visible)
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=True)
            if obj_meta:
                # Vị trí agent và object
                agent_pos = controller.last_event.metadata['agent']['position']
                obj_pos = obj_meta['position']
                dx = obj_pos['x'] - agent_pos['x']
                dz = obj_pos['z'] - agent_pos['z']
                distance = math.sqrt(dx*dx + dz*dz)

                # Góc của agent (hướng đang nhìn) - trục Y là rotation đứng
                agent_rot = controller.last_event.metadata['agent']['rotation']['y']
                # Góc tới object trong hệ tọa độ thế giới (góc từ trục Z dương)
                angle_to_obj = math.degrees(math.atan2(dx, dz))
                relative_angle = (angle_to_obj - agent_rot) % 360
                if relative_angle > 180:
                    relative_angle -= 360

                # Debug
                print(f"   [Pos] {target_obj_name}: dist={distance:.2f}, rel_angle={relative_angle:.1f}")

                if distance < near_threshold:
                    reached = True
                    break

                # Quyết định hướng di chuyển
                if abs(relative_angle) < 30:
                    # Vật ở trước mặt, tiến thẳng
                    event = controller.step(action="MoveAhead")
                elif relative_angle > 150 or relative_angle < -150:
                    # Vật ở sau, xoay 180 độ
                    event = controller.step(action="RotateRight", degrees=180)
                elif relative_angle > 0:
                    # Vật bên phải, xoay phải
                    event = controller.step(action="RotateRight", degrees=45)
                else:
                    # Vật bên trái, xoay trái
                    event = controller.step(action="RotateLeft", degrees=45)

                if not event.metadata['lastActionSuccess']:
                    print("   Hành động không thành công, thử xoay nhẹ")
                    controller.step(action="RotateRight", degrees=30)
            else:
                # Object visible nhưng không có metadata? (hiếm) – fallback dùng hint
                print("   Không lấy được metadata, dùng hint")
                # Debug: liệt kê một số object simulator báo cáo (objectType, visible, objectId)
                objs = controller.last_event.metadata.get('objects', [])
                sample = []
                for o in objs[:12]:
                    sample.append((o.get('objectType'), o.get('visible'), o.get('objectId')))
                print(f"   Simulator objects (type, visible, id): {sample}")
                direction = hint.get("target_direction")
                distance = hint.get("target_distance")
                if distance == "near":
                    reached = True
                    break
        # Điều chỉnh hướng và tiến dựa vào hướng
                if direction == "front":
                    event = controller.step(action="MoveAhead")
                    if not event.metadata['lastActionSuccess']:
                        # Thử xoay một chút để tránh
                        controller.step(action="RotateRight", degrees=30)
                elif direction == "left":
                    event = controller.step(action="RotateLeft", degrees=45)
                    if not event.metadata['lastActionSuccess']:
                        print("   Xoay trái không thành công")
                elif direction == "right":
                    event = controller.step(action="RotateRight", degrees=45)
                    if not event.metadata['lastActionSuccess']:
                        print("   Xoay phải không thành công")
                elif direction == "back":
                    # Vật ở sau lưng, xoay 180 độ
                    event = controller.step(action="RotateRight", degrees=180)
                    if not event.metadata['lastActionSuccess']:
                        print("   Xoay 180 độ không thành công")
                else:
                    # Trường hợp direction = "none" nhưng target_visible = True (hiếm), thử xoay nhẹ
                    event = controller.step(action="RotateRight", degrees=30)
                
                step_count += 1
                time.sleep(0.5)

    if not reached:
        print(f"   Không thể đến gần {target_obj_name} sau {max_steps} bước.")
    return reached

#Hàm thực thi
def execute_action(controller, action_name, target_obj_name):
    """
    Hàm PHIÊN DỊCH từ ngôn ngữ Planner sang ngôn ngữ RoboTHOR
    """
    print(f"   [Thực thi] {action_name} -> {target_obj_name if target_obj_name else ''}")

    try:
        ### NAVIGATION ###
        if action_name == "MoveTo":
            print(f"   Đang di chuyển từng bước đến {target_obj_name}...")
            success = move_to_target_vla(controller, target_obj_name)
            if not success:
                print(f"   Không thể đến {target_obj_name}.")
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
            found = False
            max_steps = 8  # 8 lần xoay 45° = 360°
            
            for i in range(max_steps):
                frame = controller.last_event.frame
                hint = vlm.check_environment(frame, target_obj_name)
                
                if hint.get("target_visible"):
                    print(f"   Đã thấy {target_obj_name} ở hướng {hint['target_direction']}, khoảng cách {hint['target_distance']} ")
                    found = True
                    break
                else:
                    # Xoay 30 độ và tiếp tục tìm
                    controller.step(action="RotateRight", degrees=45)
                    time.sleep(0.5)
            
            if not found:
                print(f"   Không tìm thấy {target_obj_name} sau khi quay 360°.")

        ### MANIPULATION ###
        #Khoảng cách tới vật thể <1.5m
        ### MANIPULATION ###
        elif action_name == "PickupObject":
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=True)
            if obj_meta:
                # Tính khoảng cách
                agent_pos = controller.last_event.metadata['agent']['position']
                obj_pos = obj_meta['position']
                dist = math.sqrt((obj_pos['x']-agent_pos['x'])**2 + (obj_pos['z']-agent_pos['z'])**2)
                if dist < 1.5:  # ngưỡng gần
                    if obj_meta.get('pickupable'):
                        controller.step(action="PickupObject", objectId=obj_meta['objectId'],
                                        forceAction=False, manualInteract=False)
                        print(f"   Đã nhặt {target_obj_name}.")
                    else:
                        print(f"   {target_obj_name} không pickupable.")
                else:
                    print(f"   {target_obj_name} ở xa (dist={dist:.2f}), không thể nhặt.")
            else:
                print(f"   Không thấy {target_obj_name}.")

        elif action_name == "PutObject":
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=True)
            if obj_meta:
                agent_pos = controller.last_event.metadata['agent']['position']
                obj_pos = obj_meta['position']
                dist = math.sqrt((obj_pos['x']-agent_pos['x'])**2 + (obj_pos['z']-agent_pos['z'])**2)
                if dist < 1.5:
                    if obj_meta.get('receptacle'):
                        controller.step(action="PutObject", objectId=obj_meta['objectId'],
                                        forceAction=False, placeStationary=True)
                        print(f"   Đã đặt đồ lên {target_obj_name}.")
                    else:
                        print(f"   {target_obj_name} không phải receptacle.")
                else:
                    print(f"   {target_obj_name} ở xa (dist={dist:.2f}), không thể đặt.")
            else:
                print(f"   Không thấy {target_obj_name}.")

        elif action_name == "OpenObject":
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=True)
            if obj_meta:
                agent_pos = controller.last_event.metadata['agent']['position']
                obj_pos = obj_meta['position']
                dist = math.sqrt((obj_pos['x']-agent_pos['x'])**2 + (obj_pos['z']-agent_pos['z'])**2)
                if dist < 1.5:
                    if obj_meta.get('openable'):
                        controller.step(action="OpenObject", objectId=obj_meta['objectId'])
                        print(f"   Đã mở {target_obj_name}.")
                    else:
                        print(f"   {target_obj_name} không openable.")
                else:
                    print(f"   {target_obj_name} ở xa.")
            else:
                print(f"   Không thấy {target_obj_name}.")

        elif action_name == "CloseObject":
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=True)
            if obj_meta:
                agent_pos = controller.last_event.metadata['agent']['position']
                obj_pos = obj_meta['position']
                dist = math.sqrt((obj_pos['x']-agent_pos['x'])**2 + (obj_pos['z']-agent_pos['z'])**2)
                if dist < 1.5:
                    if obj_meta.get('openable'):
                        controller.step(action="CloseObject", objectId=obj_meta['objectId'])
                        print(f"   Đã đóng {target_obj_name}.")
                    else:
                        print(f"   {target_obj_name} không openable.")
                else:
                    print(f"   {target_obj_name} ở xa.")
            else:
                print(f"   Không thấy {target_obj_name}.")
    except Exception as e:
        print(f"   Lỗi Simulator: {e}")

#CHƯƠNG TRÌNH CHÍNH
def main():
    controller = Controller(
        visibilityDistance=1.5,
        scene="FloorPlan3",
        width=300,
        height=300,
        fieldOfView=60,
        gridSize=0.25,
        movementGaussianSigma=0.000, #0.005
        rotateStepDegrees=90,
        rotateGaussianSigma=0.0, #0.5
        renderDepthImage=False,
        renderInstanceSegmentation=False,)
    time.sleep(2)

    # Tạo thư mục lưu frame nếu chưa có
    # frame_dir = "debug_frames"
    # os.makedirs(frame_dir, exist_ok=True)

    # 2. Chuẩn bị dữ liệu giả
# Sau controller khởi tạo
    first_frame = controller.last_event.frame
    initial_hint = vlm.check_environment(first_frame, "")  # target rỗng, chỉ lấy visible_objects
    visible_now = initial_hint.get("visible_objects", [])
    memory = f"Robot is at starting position. Agent is holding nothing. Currently visible objects: {visible_now}"
    
    # 3. Nhập lệnh
    instruction = "Pick up the Kettle and put it on the StoveBurner."

    # 4. GỌI PLANNER
    print("\nĐang gọi Gemini Planner...")
    memory = "Robot is at starting position. Agent is holding nothing"
    
    # Gọi hàm từ file gemini_planner.py
    all_objects = list(set(obj['objectType'] for obj in controller.last_event.metadata['objects']))
    plan_list = planner.get_plan(instruction, memory_context=memory, scene_objects=all_objects)
    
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
    
    time.sleep(5.0)
    event = controller.step(action = "MoveBack")
    time.sleep(5.0)
        # Chuyển image sang base64
    frame = event.frame
    img = Image.fromarray(frame)
    buffered = BytesIO()
    img.save(buffered, format="JPEG")
    img_base64 = base64.b64encode(buffered.getvalue()).decode('utf-8')
    #print("Độ dài base64:", len(img_base64))  

    img.save("final_frame.jpg")
    controller.stop()

if __name__ == "__main__":
    main()