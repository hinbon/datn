import ai2thor.controller
import time


controller = ai2thor.controller.Controller()
#controller.start()

# Kitchens: FloorPlan1 - FloorPlan30
# Living rooms: FloorPlan201 - FloorPlan230
# Bedrooms: FloorPlan301 - FloorPlan330
# Bathrooms: FloorPLan401 - FloorPlan430

controller.reset('FloorPlan28')
time.sleep(1.0) # Wait for 1 second

controller.step(dict(action='Initialize', gridSize=0.25))
time.sleep(1.0) # Wait for 1 second

event = controller.step(dict(action='MoveAhead'))
time.sleep(1.0) # Wait for 1 second

# Numpy Array - shape (width, height, channels), channels are in RGB order
event.frame
time.sleep(1.0) # Wait for 1 second

# Numpy Array in BGR order suitable for use with OpenCV
event.cv2image()
time.sleep(1.0) # Wait for 1 second

# current metadata dictionary that includes the state of the scene
event.metadata
time.sleep(1.0) # Wait for 1 second
