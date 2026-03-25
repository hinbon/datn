import base64
from io import BytesIO
import time
import math
from PIL import Image
import os
import planner as planner 
import vlm
from ai2thor.controller import Controller

view = {'av': 0, 'bv': 0, 'pv': 0}

current_target_in_reach = ""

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
    
    horizons = [
        ("Straight", 0),      
        ("Down", 30)         
    ]
    
    for horizon_name, target_angle in horizons:
        print(f"   [VLA Scan] Đang quét 360° tầng: {horizon_name}")
        
        # Điều chỉnh góc camera cho đúng với tầng đang quét
        current_horizon = controller.last_event.metadata['agent']['cameraHorizon']
        diff = target_angle - current_horizon
        
        if diff > 0.1:
            controller.step(action="LookDown", degrees=diff)
        elif diff < -0.1:
            controller.step(action="LookUp", degrees=abs(diff))
            
        time.sleep(0.3)
        
        # Bắt đầu xoay 360 độ ở tầng hiện tại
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
                
    # Trả camera về thẳng để chuẩn bị cho fallback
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
                print("   [Geometric] Đã đến vùng Metadata")
                
                #Chủ động cúi xuống
                current_horizon = controller.last_event.metadata['agent']['cameraHorizon']
                if current_horizon < 15: # Nếu đang nhìn thẳng thì mới cúi
                    controller.step(action="LookDown", degrees=30)
                    time.sleep(0.3)
                
                #Chụp ảnh kiểm tra VLA
                hint_down = check_vla_once(controller, target_obj_name)
                if hint_down.get("target_visible"):
                    print("   [Geometric] Chuyển sang VLA mode.")
                    return False, True, hint_down
                
                #Bỏ cuộc ở bước này
                #print("   [Geometric] Đã đến vị trí metadata nhưng cúi xuống vẫn không thấy object.")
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
        # Cơ chế RECOVERY: Bị mất dấu đột ngột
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

# Hàm MoveTo hybrid chính (Đã thêm Bộ Nhớ Ngắn Hạn)
def move_to_target_hybrid(controller, target_obj_name, max_steps=100, near_threshold=1.5):
    # Khai báo để hàm này được phép sửa cuốn sổ tay chung
    global current_target_in_reach 
    
    # Bước 1: Local scan
    found, hint = local_scan_vla(controller, target_obj_name)
    if found:
        print("   [Hybrid] Chuyển sang VLA mode từ local scan.")
        success = move_by_vla(controller, target_obj_name, hint, max_steps, near_threshold)
        
        if success:
            # GHI NHỚ LẠI VỊ TRÍ
            current_target_in_reach = target_obj_name.lower()
            return True
        else:
            print(f"   [Hybrid] VLA vừa mất dấu {target_obj_name}, kích hoạt Fallback tìm bằng tọa độ.")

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
        print("   [Hybrid] VLA bắt lại được mục tiêu, chuyển sang VLA mode.")
        success = move_by_vla(controller, target_obj_name, hint, max_steps, near_threshold)
        if success:
            # GHI NHỚ LẠI VỊ TRÍ
            current_target_in_reach = target_obj_name.lower()
            return True
        return False
        
    elif reached:
        print(f"   [Hybrid] Đã đến vị trí {target_obj_name}.")
        # GHI NHỚ LẠI VỊ TRÍ
        current_target_in_reach = target_obj_name.lower()
        return True
            
    else:
        # Nếu đi thất bại, nghĩa là không đứng cạnh cái gì cả, phải xóa sổ tay
        current_target_in_reach = ""
        return False

# Cập nhật execute_action: các hành động thao tác tự động gọi move_to_target_hybrid trước
def execute_action(controller, action_name, target_obj_name):
    global current_target_in_reach
    print(f"   [Thực thi] {action_name} -> {target_obj_name if target_obj_name else ''}")

    try:
        ### NAVIGATION ###
        if action_name == "MoveTo":            
            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
            else:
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
            
            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
                
            else:
                if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                    print(f"   Không thể đến gần {target_obj_name} để nhặt.")
                    return
            
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('pickupable'):
                event = controller.step(action="PickupObject", objectId=obj_meta['objectId'],
                                forceAction=True, manualInteract=False)
                if event.metadata['lastActionSuccess']:
                    frame5 = event.frame
                    img = Image.fromarray(frame5)
                    img.save(f"output/end_pickup{view['pv']}.jpg")
                    view['pv'] += 1
                    print(f"   Đã nhặt {target_obj_name} thành công.")
                else:
                    print(f"   [Lỗi AI2-THOR] Không thể nhặt: {event.metadata['errorMessage']}")
            else:
                print(f"   {target_obj_name} không pickupable hoặc không thấy ID.")

        elif action_name == "PutObject":
            
            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
                
            else:
                if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                    print(f"   Không thể đến gần {target_obj_name} để đặt.")
                    return

            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('receptacle'):

                frame1 = controller.last_event.frame
                imgg = Image.fromarray(frame1)
                imgg.save(f"output/start_put{view['bv']}.jpg")
                view['bv'] += 1

                event = controller.step(action="PutObject", objectId=obj_meta['objectId'],
                                forceAction=True, placeStationary=True)

                if event.metadata['lastActionSuccess']:
                    print(f"   Đã đặt đồ lên {target_obj_name}.")
                    frame2 = event.frame 
                    imggg = Image.fromarray(frame2)
                    imggg.save(f"output/end_put{view['av']}.jpg")
                    view['av'] += 1
                else: 
                    print(f"   [Lỗi AI2-THOR] Không thể đặt: {event.metadata['errorMessage']}")
            else:
                print(f"   {target_obj_name} không phải receptacle hoặc không thấy.")

        elif action_name == "OpenObject":

            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
                
            else:
                if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                    print(f"   Không thể đến gần {target_obj_name} để mở.")
                    return

            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('openable'):
                event=controller.step(action="OpenObject", objectId=obj_meta['objectId'],forceAction=True)
                if event.metadata['lastActionSuccess']:
                    frame3 = event.frame
                    img = Image.fromarray(frame3)
                    img.save("output/end_open.jpg")
                    print(f"   Đã mở {target_obj_name}.")
                else:
                    print(f"   Không thể mở {event.metadata['errorMessage']}.")

            else:
                print(f"   {target_obj_name} không openable hoặc không thấy.")

        elif action_name == "CloseObject":
            
            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
                
            else:
                if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                    print(f"   Không thể đến gần {target_obj_name} để đóng.")
                    return
                
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('openable'):
                event = controller.step(action="CloseObject", objectId=obj_meta['objectId'],forceAction=True)
                print(f"   Đã đóng {target_obj_name}.")
            else:
                print(f"   {target_obj_name} không openable hoặc không thấy.")

        elif action_name == "ToggleOn":
            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
            else:
                if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                    print(f"   Không thể đến gần {target_obj_name} để bật.")
                    return
            
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('toggleable'):
                event = controller.step(action="ToggleObjectOn", objectId=obj_meta['objectId'], forceAction=True)
                if event.metadata['lastActionSuccess']:
                    frame4 = event.frame
                    img = Image.fromarray(frame4)
                    img.save("output/end_toggleon.jpg")
                    print(f"   Đã bật {target_obj_name} thành công.")
                else:
                    print(f"   [Lỗi AI2-THOR] Không thể bật: {event.metadata['errorMessage']}")
            else:
                print(f"   {target_obj_name} không toggleable hoặc không tìm thấy.")

        elif action_name == "ToggleOff":
            # Kiểm tra có đang đứng cạnh target obj không
            if current_target_in_reach == target_obj_name.lower():
                print(f"   [Memory] Đã ở gần {target_obj_name}.")
            else:
                if not move_to_target_hybrid(controller, target_obj_name, near_threshold=1.5):
                    print(f"   Không thể đến gần {target_obj_name} để tắt.")
                    return
            
            obj_meta = find_object_metadata(controller, target_obj_name, require_visible=False)
            if obj_meta and obj_meta.get('toggleable'):
                event = controller.step(action="ToggleObjectOff", objectId=obj_meta['objectId'], forceAction=True)
                if event.metadata['lastActionSuccess']:
                    frame4 = event.frame
                    img = Image.fromarray(frame4)
                    img.save("output/end_toggleoff.jpg")
                    print(f"   Đã tắt {target_obj_name} thành công.")
                else:
                    print(f"   [Lỗi AI2-THOR] Không thể tắt: {event.metadata['errorMessage']}")
            else:
                print(f"   {target_obj_name} không toggleable hoặc không tìm thấy.")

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

    memory = f"Robot is at starting position. Agent is holding nothing" 
    
    instruction = "Wash the potato."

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
    

    # # Tìm metadata của vật thể (ví dụ: "Apple")
    # obj_meta = find_object_metadata(controller, "Apple", require_visible=False)

    # if obj_meta:
    #     # Trích xuất cục position
    #     vi_tri = obj_meta['position']
        
    #     # Lấy chi tiết từng trục
    #     toa_do_x = vi_tri['x']
    #     toa_do_y = vi_tri['y'] # Chiều cao (độ cao so với mặt sàn)
    #     toa_do_z = vi_tri['z']
        
    #     print(f"Tọa độ của Apple là: X={toa_do_x:.2f}, Y={toa_do_y:.2f}, Z={toa_do_z:.2f}")
    # else:
    #     print("Không tìm thấy vật thể trong metadata!")
    # # Tìm metadata của vật thể (ví dụ: "Apple")
    # obj_meta = find_object_metadata(controller, "Mug", require_visible=False)

    # if obj_meta:
    #     # Trích xuất cục position
    #     vi_tri = obj_meta['position']
        
    #     # Lấy chi tiết từng trục
    #     toa_do_x = vi_tri['x']
    #     toa_do_y = vi_tri['y'] # Chiều cao (độ cao so với mặt sàn)
    #     toa_do_z = vi_tri['z']
        
    #     print(f"Tọa độ của Mug là: X={toa_do_x:.2f}, Y={toa_do_y:.2f}, Z={toa_do_z:.2f}")
    # else:
    #     print("Không tìm thấy vật thể trong metadata!")

    obj_meta = find_object_metadata(controller, "Potato", require_visible=False)
    if obj_meta:
        # Trích xuất cục position
        vi_tri = obj_meta['position']
        
        # Lấy chi tiết từng trục
        toa_do_x = vi_tri['x']
        toa_do_y = vi_tri['y'] # Chiều cao (độ cao so với mặt sàn)
        toa_do_z = vi_tri['z']
        
        print(f"Tọa độ của Potato là: X={toa_do_x:.2f}, Y={toa_do_y:.2f}, Z={toa_do_z:.2f}")
    else:
        print("Không tìm thấy vật thể trong metadata!")

    obj_meta = find_object_metadata(controller, "SinkBasin", require_visible=False)
    if obj_meta:
        # Trích xuất cục position
        vi_tri = obj_meta['position']
        
        # Lấy chi tiết từng trục
        toa_do_x = vi_tri['x']
        toa_do_y = vi_tri['y'] # Chiều cao (độ cao so với mặt sàn)
        toa_do_z = vi_tri['z']
        
        print(f"Tọa độ của SinkBasin là: X={toa_do_x:.2f}, Y={toa_do_y:.2f}, Z={toa_do_z:.2f}")
    else:
        print("Không tìm thấy vật thể trong metadata!")
    frame = event.frame
    img = Image.fromarray(frame)
    img.save("output/end_view.jpg")

    time.sleep(3.0)
    controller.stop()

if __name__ == "__main__":
    main()