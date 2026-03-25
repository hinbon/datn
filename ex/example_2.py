import ai2thor.controller
import time

mug_found = 0
microwave_found = 0


controller = ai2thor.controller.Controller(visibilityDistance=20,width=600, height=600)
#controller.start()

controller.reset('FloorPlan28', visibilityDistance=20,width=600, height=600)

controller.step(dict(action='Initialize', gridSize=0.25))

controller.step(dict(action='Teleport', x=-2.5, y=0.900998235, z=-3.0))


event = controller.step(dict(action='LookDown'))
time.sleep(1.0) # Wait for 1 second


print('Looking for a Mug.... ')
#print('Rotate right ...180 !')
#event = controller.step(dict(action='RotateLeft', degrees=180))


# In FloorPlan28, the agent should now be looking at a mug
print('Where is the Mug? Looking and detect objects....')

for o in event.metadata['objects']:
	if o['visible']:
		print(o['objectType'])
	
	if o['objectType'] == 'Mug':
		mug_found = 1
		
		print('Mug found...try to pick up')
		print('Visible = ', o['visible'], '; pickable = ', o['pickupable'])
		
	if o['visible'] and o['pickupable'] and o['objectType'] == 'Mug':
		print('going to pick up Mug..')
		event = controller.step(dict(action='PickupObject', objectId=o['objectId']), raise_for_failure=True)
		mug_object_id = o['objectId']
		break


if mug_found == 1:
	print('Mug found: ' + mug_object_id)
		

# the agent now has the Mug in its inventory
# to put it into the Microwave, we need to open the microwave first
print('Going to put Mug into Microwave')

event = controller.step(dict(action='LookUp'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='RotateLeft'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveLeft'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveLeft'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveLeft'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveLeft'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

for o in event.metadata['objects']:
    if o['visible'] and o['openable'] and o['objectType'] == 'Microwave':
        event = controller.step(dict(action='OpenObject', objectId=o['objectId']), raise_for_failure=True)
        receptacle_object_id = o['objectId']
        microwave_found = 1
        break

if microwave_found == 1:
	print('Microwave found....'+receptacle_object_id)
else:
	print('Microwave not found....')


event = controller.step(dict(
    action='PutObject',
    objectId=receptacle_object_id), raise_for_failure=True)

time.sleep(1.0) # Wait for 1 second


# close the microwave
print('Close Microwave...')
event = controller.step(dict(
    action='CloseObject',
    objectId=receptacle_object_id), raise_for_failure=True)
    
