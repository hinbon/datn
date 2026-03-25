from ai2thor.controller import Controller
import time

controller = Controller(
        visibilityDistance=1.5,
        scene="FloorPlan3",
        width=600,
        height=600,
        fieldOfView=60,
        gridSize=0.25,
        movementGaussianSigma=0.000,
        rotateStepDegrees=90,
        rotateGaussianSigma=0.0,
        renderDepthImage=False,
        renderInstanceSegmentation=False,
)

#event = controller.step(action = "MoveAhead")
time.sleep(1.0)

event = controller.last_event

print("Các vật robot có thể nhìn thấy")
for obj in event.metadata['objects']:
    if obj.get('visible', False):
        print(f"{obj.get('objectType')}")
        print(f"   ID: {obj.get('objectId')}")
        print(f"   Khoảng cách: {obj.get('distance'):.2f}")

for obj in event.metadata['objects']:
    # if obj['objectType'] == 'Pot' and obj['visible']:
    #     print("Thấy cái nồi rồi")
    #     print('Visible = ', obj['visible'], '; pickable = ', obj['pickupable'])
    if obj['pickupable'] and obj['objectType'] == 'Pot':
        print(f"Thử nhặt nồi tại chỗ này {obj['objectId']}")
        event = controller.step(
            action="PickupObject",
            objectId=obj['objectId'],
            forceAction=False,
            manualInteract=False
        )
        if not event.metadata['lastActionSuccess']:
            print(f"Lỗi: {event.metadata['errorMessage']}")
        else:
            print("Nhặt được nồi rồi nha")
            break

# print("Giờ đi kiếm cái bếp lửa")

# event = controller.step(action = "RotateLeft")
# time.sleep(1.0)

# print("Các vật robot có thể nhìn thấy")
# for obj in event.metadata['objects']:
#     if obj.get('visible', False):
#         print(f"{obj.get('objectType')}")
#         print(f"   ID: {obj.get('objectId')}")
#         print(f"   Khoảng cách: {obj.get('distance'):.2f}")

# for obj in event.metadata['objects']:
#     if obj['objectType'] == 'StoveBurner' and obj['visible']:
#         print("Thấy cái bếp rồi")
#         print('Visible = ', obj['visible'], '; Receptacle = ', obj['receptacle'])

#     if obj['visible'] and obj['receptacle'] and obj['objectType'] == 'StoveBurner':
#         print(f"Đặt cái nồi lên vị trí này")
#         event = controller.step(
#            action="PutObject", 
#            objectId=obj['objectId'], 
#            forceAction=False, 
#            placeStationary=True
#         )
#         if not event.metadata['lastActionSuccess']:
#             print(f"Lỗi: {event.metadata['errorMessage']}")
#         else:
#             print("Done")
#             break

event = controller.step(action = "MoveBack")
time.sleep(1.0)

time.sleep(5.0) # Wait for 10 second
controller.stop()