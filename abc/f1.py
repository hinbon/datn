import time
from PIL import Image
import os
import math
import planner as planner
import vlm
from ai2thor.controller import Controller




#Hàm cung cấp list danh sách vật cho scene_objects
def find_object_metadata(controller, object_type, require_visible=True):
    for obj in controller.last_event.metadata['objects']:
        if obj['objectType'] == object_type:
            if require_visible and not obj['visible']:
                continue
            return obj
    return None


def move_to_target_vla(controller, target_obj_name, max_steps=50):
    """
    Di chuyển từng bước dựa trên phản hồi VLA để đến gần target.
    Trả về True nếu đến được khoảng cách 'near', False nếu quá số bước.
    """
    step_count = 0
    reached = False
   
    while step_count < max_steps:
        # Lấy frame hiện tại
        frame = controller.last_event.frame
       
        # Gọi VLA để phân tích
        hint = vlm.check_environment(frame, target_obj_name)
       
        if not hint.get("target_visible"):
            print("   Không thấy target, xoay tìm...")
            # Xoay 30 độ để mở rộng tầm nhìn
            event = controller.step(action="RotateRight", degrees=30)
            if not event.metadata['lastActionSuccess']:
                print("   Không thể xoay, có thể bị kẹt?")
                break
            time.sleep(0.5)
            step_count += 1
            continue
       
        # Target đang nhìn thấy
        direction = hint.get("target_direction")
        distance = hint.get("target_distance")
        print(f"   Thấy {target_obj_name}: hướng {direction}, khoảng cách {distance}")
       
        if distance == "near":
            print("   Đã ở gần target.")
            reached = True
            break
       
        # Điều chỉnh hướng và tiến dựa vào hướng
        if direction == "front":
            event = controller.step(action="MoveAhead")
            if not event.metadata['lastActionSuccess']:
                print("   Không thể tiến, có thể gặp chướng ngại vật.")
                # Thử xoay một chút để tránh
                controller.step(action="RotateRight", degrees=15)
            else:
                print("   Tiến một bước.")
        elif direction == "left":
            event = controller.step(action="RotateLeft", degrees=15)
            if not event.metadata['lastActionSuccess']:
                print("   Xoay trái không thành công?")
            else:
                print("   Xoay trái 15 độ.")
        elif direction == "right":
            event = controller.step(action="RotateRight", degrees=15)
            if not event.metadata['lastActionSuccess']:
                print("   Xoay phải không thành công?")
            else:
                print("   Xoay phải 15 độ.")
        elif direction == "back":
            # Vật ở sau lưng, xoay 180 độ
            event = controller.step(action="RotateRight", degrees=180)
            if not event.metadata['lastActionSuccess']:
                print("   Xoay 180 độ không thành công?")
            else:
                print("   Xoay 180 độ.")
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
            print("   Robot đang tìm kiếm bằng VLA...")
            found = False
            max_steps = 12  # 12 lần xoay 30° = 360°
           
            for i in range(max_steps):
                frame = controller.last_event.frame
                hint = vlm.check_environment(frame, target_obj_name)
               
                if hint.get("target_visible"):
                    print(f"   Đã thấy {target_obj_name} ở hướng {hint['target_direction']}, khoảng cách {hint['target_distance']}")
                    found = True
                    break
                else:
                    # Xoay 30 độ và tiếp tục tìm
                    controller.step(action="RotateRight", degrees=30)
                    time.sleep(0.5)
           
            if not found:
                print(f"   Không tìm thấy {target_obj_name} sau khi quay 360°.")


        ### MANIPULATION ###
        #Khoảng cách tới vật thể <1.5m
        ### MANIPULATION ###
        elif action_name == "PickupObject":
            frame = controller.last_event.frame
            hint = vlm.check_environment(frame, target_obj_name)
            if hint.get("target_visible") and hint.get("target_distance") == "near":
                obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
                if obj_meta:
                    controller.step(
                        action="PickupObject",
                        objectId=obj_meta['objectId'],
                        forceAction=False,
                        manualInteract=False)
                    print(f"   Đã nhặt {target_obj_name}.")
                else:
                    print(f"   Không tìm thấy objectId cho {target_obj_name}.")
            else:
                print(f"   Không thấy {target_obj_name} ở gần, không thể nhặt.")


        elif action_name == "PutObject":
            frame = controller.last_event.frame
            hint = vlm.check_environment(frame, target_obj_name)
            if hint.get("target_visible") and hint.get("target_distance") == "near":
                obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
                if obj_meta:
                    controller.step(
                        action="PutObject",
                        objectId=obj_meta['objectId'],
                        forceAction=False,
                        placeStationary=True)
                    print(f"   Đã đặt đồ lên {target_obj_name}.")
                else:
                    print(f"   Không tìm thấy objectId cho {target_obj_name}.")
            else:
                print(f"   Không thấy {target_obj_name} ở gần, không thể đặt đồ lên.")


        elif action_name == "OpenObject":
            frame = controller.last_event.frame
            hint = vlm.check_environment(frame, target_obj_name)
            if hint.get("target_visible") and hint.get("target_distance") == "near":
                obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
                if obj_meta:
                    controller.step(action="OpenObject", objectId=obj_meta['objectId'])
                    print(f"   Đã mở {target_obj_name}.")
                else:
                    print(f"   Không tìm thấy objectId cho {target_obj_name}.")
            else:
                print(f"   Không thấy {target_obj_name} ở gần, không thể mở.")


        elif action_name == "CloseObject":
            frame = controller.last_event.frame
            hint = vlm.check_environment(frame, target_obj_name)
            if hint.get("target_visible") and hint.get("target_distance") == "near":
                obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
                if obj_meta:
                    controller.step(action="CloseObject", objectId=obj_meta['objectId'])
                    print(f"   Đã đóng {target_obj_name}.")
                else:
                    print(f"   Không tìm thấy objectId cho {target_obj_name}.")
            else:
                print(f"   Không thấy {target_obj_name} ở gần, không thể đóng.")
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
    visible_objects = [o['objectType'] for o in controller.last_event.metadata['objects'] if o['visible']]    
    print(f"Vật thể nhìn thấy (Mock VLA): {visible_objects}")
   
    # 3. Nhập lệnh
    instruction = "Pick the pot and put the pot on the stoveburner"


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


    time.sleep(10)
    controller.stop()


if __name__ == "__main__":
    main()
