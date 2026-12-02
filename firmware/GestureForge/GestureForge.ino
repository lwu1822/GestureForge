// Arduino sketch entry point. Implementation in controller.cpp avoids
// Arduino's automatic prototype generation for private C++ functions.
void controllerSetup();
void controllerLoop();
void setup() { controllerSetup(); }
void loop() { controllerLoop(); }