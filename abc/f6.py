import base64
from io import BytesIO
import time
import math
from PIL import Image
import os
import planner as planner 
import vlm
from ai2thor.controller import Controller

def find_object_metadata(controller, object_type, require_visible=True):
    for obj in controller.last_event.metadata['objects']:
        if obj['objectType'] == object_type:
            if require_visible and not obj['visible']:
                continue
            return obj
    return None

# Hàm kiểm tra VLA có tích hợp Bộ lọc Chống Ảo Giác
def check_vla_once(controller, target_obj_name):
    frame = controller.last_event.frame
    hint = vlm.check_environment(frame, target_obj_name)
    
    if hint.get("target_visible"):
        # Lấy vị trí hiện tại của Agent
        agent_pos = controller.last_event.metadata['agent']['position']
        
        is_actually_near = False
        for obj in controller.last_event.metadata['objects']:
            if target_obj_name.lower() in obj['objectType'].lower():
                # Tính khoảng cách vật lý thực tế từ Agent đến vật thể
                dx = obj['position']['x'] - agent_pos['x']
                dz = obj['position']['z'] - agent_pos['z']
                dist = math.sqrt(dx**2 + dz**2)
                
                # Nếu khoảng cách < 2.0 mét, chứng tỏ vật thể đó thực sự có thể lọt vào camera
                if dist < 2.0: 
                    is_actually_near = True
                    break
                    
        # Nếu VLA báo thấy, nhưng game engine báo vật thể đó ở tít xa hoặc không tồn tại
        if not is_actually_near:
            print(f"   [VLA Guard] Cảnh báo Ảo giác: VLA có thể đã nhìn nhầm vật khác thành {target_obj_name}.")
            # Ép VLA phải thừa nhận là không thấy, để nó fallback về Geometric Navigation
            hint["target_visible"] = False
            hint["target_direction"] = "none"
            hint["target_distance"] = "none"
    
    return hint

def reset_camera_pitch(controller):
    """Đưa camera về góc nhìn thẳng ngang tầm mắt (horizon = 0)."""
    horizon = controller.last_event.metadata['agent']['cameraHorizon']
    
    # Đưa về 0 bằng cách xoay ngược lại một góc đúng bằng horizon hiện tại
    if horizon > 0.1:  # Đang nhìn xuống (số dương)
        controller.step(action="LookUp", degrees=horizon)
    elif horizon < -0.1: # Đang nhìn lên (số âm)
        controller.step(action="LookDown", degrees=abs(horizon))
    time.sleep(0.2)

# Hàm quét 360 độ bằng VLA (trả về found, hint)
def local_scan_vla(controller, target_obj_name, max_rotations=8):
    """Quét 360 độ theo 2 tầng: Thẳng ngang tầm mắt -> Nhìn xuống mặt bàn/bếp"""
    
    # Đảm bảo luôn bắt đầu quét ở góc nhìn thẳng
    reset_camera_pitch(controller)
    
    # Rút gọn danh sách chỉ còn 2 tầng
    horizons = [
        ("Straight", 0),      
        ("Down", 30)         
    ]
    
    for horizon_name, target_angle in horizons:
        print(f"   [VLA Scan] Đang quét 360° tầng: {horizon_name}")
        
        # 1. Điều chỉnh góc camera cho đúng với tầng đang quét
        current_horizon = controller.last_event.metadata['agent']['cameraHorizon']
        diff = target_angle - current_horizon
        
        if diff > 0.1:
            controller.step(action="LookDown", degrees=diff)
        elif diff < -0.1:
            controller.step(action="LookUp", degrees=abs(diff))
            
        time.sleep(0.3)
        
        # 2. Bắt đầu xoay 360 độ ở tầng hiện tại
        for i in range(max_rotations):
            hint = check_vla_once(controller, target_obj_name)
            if hint.get("target_visible"):
                print(f"   [VLA Scan] Đã thấy {target_obj_name} ở hướng {hint['target_direction']} (Góc: {horizon_name})")
                
                # Giữ nguyên góc nhìn để Agent đi tới không bị mất dấu
                return True, hint
            
            # Xoay 45 độ ngang
            if i < max_rotations - 1:
                controller.step(action="RotateRight", degrees=45)
                time.sleep(0.3)
                
    # 3. Nếu quét hết 2 tầng không thấy, trả camera về thẳng để chuẩn bị cho fallback
    print(f"   [VLA Scan] Không tìm thấy {target_obj_name} sau khi quét 2 tầng.")
    reset_camera_pitch(controller)
    return False, {}

# Hàm geometric navigation có kiểm tra VLA ở mỗi bước
def geometric_navigation_with_vla_check(controller, target_pos, target_obj_name, near_threshold=1.5, step_size=0.25):
    """
    Di chuyển đến target_pos theo metadata.
    Ở mỗi bước, kiểm tra VLA để xem object có xuất hiện không.
    Trả về (reached, switched_to_vla, hint) 
    - reached: True nếu đến nơi (dù không thấy object)
    - switched_to_vla: True nếu phát hiện object và chuyển sang VLA mode
    - hint: hint của lần phát hiện (nếu có)
    """
    max_steps = 50
    for step in range(max_steps):
        # Kiểm tra VLA trước
        hint = check_vla_once(controller, target_obj_name)
        if hint.get("target_visible"):
            print("   [Geometric] Phát hiện object qua VLA, chuyển sang VLA mode.")
            return False, True, hint

        agent_pos = controller.last_event.metadata['agent']['position']
        dx = target_pos['x'] - agent_pos['x']
        dz = target_pos['z'] - agent_pos['z']
        distance = math.sqrt(dx**2 + dz**2)

        # Tính góc đến target
        agent_rot = controller.last_event.metadata['agent']['rotation']['y']
        angle_to_target = math.degrees(math.atan2(dx, dz))
        relative_angle = (angle_to_target - agent_rot) % 360
        if relative_angle > 180:
            relative_angle -= 360

        if distance < near_threshold:
            if abs(relative_angle) <= 30:
                print("   [Geometric] Đã đến vùng Metadata, tự động cúi xuống kiểm tra điểm mù...")
                
                # 1. Chủ động cúi xuống
                current_horizon = controller.last_event.metadata['agent']['cameraHorizon']
                if current_horizon < 15: # Nếu đang nhìn thẳng thì mới cúi
                    controller.step(action="LookDown", degrees=30)
                    time.sleep(0.3)
                
                # 2. Chụp ảnh kiểm tra VLA
                hint_down = check_vla_once(controller, target_obj_name)
                if hint_down.get("target_visible"):
                    print("   [Geometric] Bắt được mục tiêu sau khi cúi xuống! Chuyển sang VLA mode.")
                    return False, True, hint_down
                
                # 3. Cúi xuống rồi mà vẫn không thấy -> Bỏ cuộc ở bước này
                print("   [Geometric] Đã đến vị trí metadata nhưng cúi xuống vẫn không thấy object.")
                reset_camera_pitch(controller) # Ngẩng lên lại cho chuẩn dáng
                return True, False, {}
        # Xoay để hướng về target
        if abs(relative_angle) > 30:
            if relative_angle > 0:
                controller.step(action="RotateRight", degrees=min(45, abs(relative_angle)))
            else:
                controller.step(action="RotateLeft", degrees=min(45, abs(relative_angle)))
        else:
            # Tiến về trước
            event = controller.step(action="MoveAhead", moveMagnitude=step_size)
            if not event.metadata['lastActionSuccess']:
                # Nếu không tiến được, thử xoay nhẹ
                controller.step(action="RotateRight", degrees=15)

        time.sleep(0.3)

    print("   [Geometric] Hết số bước mà chưa đến được target.")
    return False, False, {}

# Hàm điều khiển theo VLA (có fallback)
def move_by_vla(controller, target_obj_name, initial_hint, max_steps=50, near_threshold=1.5):
    """Điều khiển dựa trên hint VLA, nếu mất dấu thì trả về False để dùng lại geometric."""
    step_count = 0
    while step_count < max_steps:
        hint = check_vla_once(controller, target_obj_name)
# CƠ CHẾ RECOVERY: Bị mất dấu đột ngột
        if not hint.get("target_visible"):
            current_horizon = controller.last_event.metadata['agent']['cameraHorizon']
            
            # Nếu đang nhìn thẳng, rất có thể do tiến lại gần nên vật bị rớt xuống dưới khung hình
            if current_horizon < 15:
                print("   [VLA] Đột ngột mất dấu! Đang thử cúi xuống để tìm lại...")
                controller.step(action="LookDown", degrees=30)
                time.sleep(0.3)
                
                # Check lại lần nữa
                hint = check_vla_once(controller, target_obj_name)
                
                if hint.get("target_visible"):
                    print("   [VLA] Phục hồi thành công! Đã nhìn thấy vật thể trở lại.")
                    # Nếu thấy lại, vòng lặp tự động chạy tiếp xuống dưới
                else:
                    print("   [VLA] Cúi xuống vẫn không thấy. Trả quyền về cho Geometric.")
                    reset_camera_pitch(controller)
                    return False
            else:
                # Nếu đã cúi rồi mà vẫn mất dấu, thì chịu thua thật
                print("   [VLA] Mất dấu object hoàn toàn, trả quyền về Geometric.")
                reset_camera_pitch(controller)
                return False

        direction = hint.get("target_direction")
        distance_str = hint.get("target_distance")

        if distance_str == "near":
            print("   [VLA] Đã đến gần object.")
            return True

        # Quyết định hành động với góc xoay nhỏ hơn 
        if direction == "front":
            event = controller.step(action="MoveAhead")
        elif direction == "left":
            event = controller.step(action="RotateLeft", degrees=15)
        elif direction == "right":
            event = controller.step(action="RotateRight", degrees=15)
        elif direction == "back":
            event = controller.step(action="RotateRight", degrees=180)
        elif direction == "none":
            # Khi VLA thấy vật nhưng không rõ hướng, thường là đang đối diện hoặc vật quá to.
            # Tiến lên phía trước một chút thay vì tự xoay đi chỗ khác.
            print("   [VLA] Hướng 'none', đang đối diện hoặc vật cản lớn, tiến lên cẩn thận.")
            event = controller.step(action="MoveAhead", moveMagnitude=0.1)
        else:
            event = controller.step(action="RotateRight", degrees=15)

        # Nếu bị kẹt (đụng tường/vật cản)
        if not event.metadata['lastActionSuccess']:
            print("   [VLA] Kẹt vật cản, xoay nhẹ để lách.")
            controller.step(action="RotateRight", degrees=15)

        step_count += 1
        time.sleep(0.3)

    print(f"   [VLA] Hết số bước ({max_steps}) mà chưa đến gần.")
    return False

# Hàm MoveTo hybrid chính
def move_to_target_hybrid(controller, target_obj_name, max_steps=100, near_threshold=1.5):
    """
    Chiến lược hybrid 3 bước liên hoàn:
    1. Local scan bằng VLA.
    2. Nếu không thấy (hoặc đang VLA mà mất dấu), dùng metadata để geometric navigation.
    3. Trong lúc geometric, nếu VLA thấy lại, lập tức chuyển về VLA mode.
    """
    # Bước 1: Local scan
    found, hint = local_scan_vla(controller, target_obj_name)
    if found:
        print("   [Hybrid] Chuyển sang VLA mode từ local scan.")
        success = move_by_vla(controller, target_obj_name, hint, max_steps, near_threshold)
        
        # Nếu thất bại (mất dấu), KHÔNG return False, mà để code chạy tiếp xuống Bước 2.
        if success:
            return True
        else:
            print(f"   [Hybrid] VLA vừa mất dấu {target_obj_name}, kích hoạt Fallback tìm bằng tọa độ...")

    # Bước 2: Không thấy hoặc VLA vừa mất dấu, lấy tọa độ metadata để mò đường
    obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
    if not obj_meta:
        print(f"   [Hybrid] Không tìm thấy {target_obj_name} trong metadata.")
        return False

    target_pos = obj_meta['position']
    print(f"   [Hybrid] Bắt đầu geometric navigation đến: {target_pos}")

    # Geometric navigation có kiểm tra VLA
    reached, switched, hint = geometric_navigation_with_vla_check(controller, target_pos, target_obj_name, near_threshold)

    if switched:
        # Đang đi geometric thì VLA lại nhìn thấy object
        print("   [Hybrid] VLA bắt lại được mục tiêu, chuyển sang VLA mode.")
        success = move_by_vla(controller, target_obj_name, hint, max_steps, near_threshold)
        return success
        
    elif reached:
        # Đã đến tọa độ metadata nhưng VLA vẫn chưa xác nhận được
        print(f"   [Hybrid] Đã đến vị trí {target_obj_name}.")
        # found, hint = local_scan_vla(controller, target_obj_name, max_rotations=4)
        # if found:
        #     return move_by_vla(controller, target_obj_name, hint, max_steps, near_threshold)
        # else:
        #     print(f"   [Hybrid] Cả Geometric và VLA đều không thể tiếp cận {target_obj_name}.")
        return True
            
    else:
        # Hết số bước di chuyển
        return False

# Cập nhật execute_action: các hành động thao tác tự động gọi move_to_target_hybrid trước
def execute_action(controller, action_name, target_obj_name):
    print(f"   [Thực thi] {action_name} -> {target_obj_name if target_obj_name else ''}")

    try:
        ### NAVIGATION ###
        if action_name == "MoveTo":
            print(f"   Đang di chuyển hybrid đến {target_obj_name}...")
            success = move_to_target_hybrid(controller, target_obj_name)
            if not success:
                print(f"   Không thể đến {target_obj_name}.")
        elif action_name == "RotateLeft":
            controller.step(action="RotateLeft", degrees=60)
        elif action_name == "RotateRight":
            controller.step(action="RotateRight", degrees=60)
        elif action_name == "LookUp":
            controller.step(action="LookUp", degrees=30)
        elif action_name == "LookDown":
            controller.step(action="LookDown", degrees=30)

        ### SEARCHING ###
        elif action_name == "FindObject":
            found, _ = local_scan_vla(controller, target_obj_name)
            if not found:
                # Fallback: dùng metadata để đến vị trí ước tính
                obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
                if obj_meta:
                    print(f"   [FindObject] Di chuyển đến vị trí metadata của {target_obj_name}")
                    # Dùng geometric không kiểm tra VLA (vì đang tìm)
                    geometric_navigation_with_vla_check(controller, obj_meta['position'], target_obj_name)

        ### MANIPULATION ###
        elif action_name == "PickupObject":
            # Đảm bảo đã đến gần object
            if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                print(f"   Không thể đến gần {target_obj_name} để nhặt.")
                return
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('pickupable'):
                event = controller.step(action="PickupObject", objectId=obj_meta['objectId'],
                                forceAction=True, manualInteract=False)
                if event.metadata['lastActionSuccess']:
                    print(f"   Đã nhặt {target_obj_name} thành công.")
                else:
                    print(f"   [Lỗi AI2-THOR] Không thể nhặt: {event.metadata['errorMessage']}")
            else:
                print(f"   {target_obj_name} không pickupable hoặc không thấy ID.")

        elif action_name == "PutObject":
            if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                print(f"   Không thể đến gần {target_obj_name} để đặt.")
                return
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('receptacle'):

                frame1 = controller.last_event.frame
                imgg = Image.fromarray(frame1)
                imgg.save("before_put_view.jpg")

                event = controller.step(action="PutObject", objectId=obj_meta['objectId'],
                                forceAction=True, placeStationary=True)
                print(f"   Đã đặt đồ lên {target_obj_name}.")

                if event.metadata['lastActionSuccess']:
                    frame2 = event.frame 
                    imggg = Image.fromarray(frame2)
                    imggg.save("after_put_view.jpg")
            else:
                print(f"   {target_obj_name} không phải receptacle hoặc không thấy.")

        elif action_name == "OpenObject":
            if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                print(f"   Không thể đến gần {target_obj_name} để mở.")
                return
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('openable'):
                event=controller.step(action="OpenObject", objectId=obj_meta['objectId'],forceAction=True)
                if event.metadata['lastActionSuccess']:
                    print(f"   Đã mở {target_obj_name}.")
                else:
                    print(f"   Không thể mở {event.metadata['errorMessage']}.")

            else:
                print(f"   {target_obj_name} không openable hoặc không thấy.")

        elif action_name == "CloseObject":
            if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                print(f"   Không thể đến gần {target_obj_name} để đóng.")
                return
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('openable'):
                controller.step(action="CloseObject", objectId=obj_meta['objectId'],forceAction=True)
                print(f"   Đã đóng {target_obj_name}.")
            else:
                print(f"   {target_obj_name} không openable hoặc không thấy.")

    except Exception as e:
        print(f"   Lỗi Simulator: {e}")

# CHƯƠNG TRÌNH CHÍNH

def main():
    controller = Controller(
        visibilityDistance=1.5,
        scene="FloorPlan3",
        width=300,
        height=300,
        fieldOfView=60,
        gridSize=0.25,
        movementGaussianSigma=0.000,
        rotateStepDegrees=90,
        rotateGaussianSigma=0.0,
        renderDepthImage=False,
        renderInstanceSegmentation=False,
    )
    time.sleep(2)

    #first_frame = controller.last_event.frame
    #initial_hint = vla.check_environment(first_frame, "")
    #visible_now = initial_hint.get("visible_objects", [])
    memory = f"Robot is at starting position. Agent is holding nothing" #Currently visible objects: {visible_now}
    
    instruction = "Pick up the spoon."

    print("\nĐang gọi Gemini Planner...")
    all_objects = list(set(obj['objectType'] for obj in controller.last_event.metadata['objects']))
    plan_list = planner.get_plan(instruction, memory_context=memory, scene_objects=all_objects)
    
    if not plan_list:
        print("Không lập được kế hoạch.")
        return
    print(f"\nLệnh:{instruction}")
    print(f"\nNhận được kế hoạch {len(plan_list)} bước. Bắt đầu thực thi!\n")

    for step in plan_list:
        step_num = step.get('step', 0)
        action = step['action']
        target = step['object']
        print(f"Bước {step_num}: {action} [{target}]")
        execute_action(controller, action, target)
        time.sleep(1.5)

    print("\nDone.")
    
    time.sleep(3.0)
    event = controller.step(action = "MoveBack")
    time.sleep(3.0)

    frame = event.frame
    img = Image.fromarray(frame)
    img.save("end_view.jpg")

    controller.stop()

if __name__ == "__main__":
    main()