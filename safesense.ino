/*
  SafeSense — Firmware ESP32
  ---------------------------------------------------------
  Architecture (PC-in-the-loop) :
    1. L'ESP32 lit les capteurs (distance, vibration, gaz)
    2. Il envoie ces valeurs au PC via le port série, au format CSV :
         distance,vibration,presence
    3. Le PC (dashboard.py) reçoit cette ligne, fait la prédiction avec
       le modèle entraîné, et renvoie un code : 'N' (Normal), 'A' (Alerte)
       ou 'D' (Danger)
    4. L'ESP32 affiche ce niveau sur l'OLED + LED + buzzer
    5. Sécurité : si le PC ne répond pas pendant PC_TIMEOUT_MS, l'ESP32
       passe automatiquement en "Danger" (fail-safe)

  Capteurs :
    - HC-SR04 (ultrasons)      : TRIG = GPIO5, ECHO = GPIO18
    - MPU-9250 (IMU, I2C)      : SDA = GPIO21, SCL = GPIO22, adresse 0x68
    - Flying Fish (gaz)        : GPIO19 (sortie numérique)
    - OLED SSD1306 (I2C)       : même bus que le MPU-9250, adresse 0x3C
    - Buzzer                   : GPIO4
    - LED                      : GPIO2

  IMPORTANT (câblage HC-SR04) : l'ECHO sort en 5V, l'ESP32 lit en 3.3V.
  Un pont diviseur de tension (1k ohm / 2k ohm) est obligatoire sur l'ECHO
  pour ne pas endommager la carte.

  Bibliothèques nécessaires (Arduino IDE > Outils > Gérer les bibliothèques) :
    - Adafruit SSD1306
    - Adafruit GFX Library
  (installer aussi leurs dépendances si demandé)

  Carte à sélectionner dans Arduino IDE : "ESP32 Dev Module"
*/

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

// ---------- Broches ----------
#define TRIG_PIN      5
#define ECHO_PIN      18
#define GAS_PIN       19
#define BUZZER_PIN    4
#define LED_PIN       2

#define MPU_ADDR       0x68
#define SCREEN_WIDTH   128
#define SCREEN_HEIGHT  64
#define OLED_RESET     -1
#define SCREEN_ADDRESS 0x3C

Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, OLED_RESET);

// ---------- Fenêtre glissante pour la vibration ----------
#define WINDOW_SIZE 10
float accelWindow[WINDOW_SIZE];
int windowIndex = 0;
bool windowFilled = false;

// ---------- Sécurité : timeout de réponse PC ----------
#define PC_TIMEOUT_MS 5000
unsigned long lastPcResponse = 0;
char currentRisk = 'N'; // 'N' Normal, 'A' Alerte, 'D' Danger

void setup() {
  Serial.begin(115200);
  Wire.begin(21, 22); // SDA, SCL

  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  pinMode(GAS_PIN, INPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);

  initMPU9250();

  if (!display.begin(SSD1306_SWITCHCAPVCC, SCREEN_ADDRESS)) {
    Serial.println("Erreur OLED");
  }
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.println("SafeSense - Init OK");
  display.display();

  lastPcResponse = millis();
}

void loop() {
  float distance = readDistanceCm();
  float vibration = readVibrationStdDev();
  int presence = digitalRead(GAS_PIN); // capteur gaz (Flying Fish)

  // Envoi au PC au format CSV
  Serial.print(distance, 1);
  Serial.print(",");
  Serial.print(vibration, 2);
  Serial.print(",");
  Serial.println(presence);

  // Lecture non bloquante de la réponse du PC
  if (Serial.available() > 0) {
    char code = Serial.read();
    if (code == 'N' || code == 'A' || code == 'D') {
      currentRisk = code;
      lastPcResponse = millis();
    }
  }

  // Sécurité : si le PC ne répond plus, on force Danger
  if (millis() - lastPcResponse > PC_TIMEOUT_MS) {
    currentRisk = 'D';
  }

  applyRiskLevel(currentRisk, distance, vibration, presence);

  delay(150);
}

// ---------- Distance (HC-SR04) ----------
float readDistanceCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  long duration = pulseIn(ECHO_PIN, HIGH, 30000); // timeout 30ms (~5m)
  if (duration == 0) return 400.0; // rien détecté dans la plage

  float distanceCm = duration * 0.0343 / 2.0;
  return distanceCm;
}

// ---------- MPU-9250 ----------
void initMPU9250() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x6B); // registre PWR_MGMT_1
  Wire.write(0);    // réveil du capteur
  Wire.endTransmission(true);
}

float readVibrationStdDev() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B); // registre de départ (ACCEL_XOUT_H)
  Wire.endTransmission(false);
  Wire.requestFrom(MPU_ADDR, 6, true);

  int16_t ax = Wire.read() << 8 | Wire.read();
  int16_t ay = Wire.read() << 8 | Wire.read();
  int16_t az = Wire.read() << 8 | Wire.read();

  float axG = ax / 16384.0;
  float ayG = ay / 16384.0;
  float azG = az / 16384.0;

  float magnitude = sqrt(axG * axG + ayG * ayG + azG * azG);

  accelWindow[windowIndex] = magnitude;
  windowIndex = (windowIndex + 1) % WINDOW_SIZE;
  if (windowIndex == 0) windowFilled = true;

  int count = windowFilled ? WINDOW_SIZE : windowIndex;
  if (count < 2) return 0.0;

  float mean = 0;
  for (int i = 0; i < count; i++) mean += accelWindow[i];
  mean /= count;

  float variance = 0;
  for (int i = 0; i < count; i++) variance += pow(accelWindow[i] - mean, 2);
  variance /= count;

  return sqrt(variance);
}

// ---------- Affichage + alarme ----------
void applyRiskLevel(char risk, float distance, float vibration, int presence) {
  display.clearDisplay();
  display.setCursor(0, 0);
  display.setTextSize(1);
  display.print("D:"); display.print(distance, 1); display.print("cm ");
  display.print("V:"); display.println(vibration, 2);
  display.print("Gaz: "); display.println(presence ? "OUI" : "NON");

  display.setTextSize(2);
  display.setCursor(0, 30);

  switch (risk) {
    case 'N':
      display.println("NORMAL");
      digitalWrite(LED_PIN, LOW);
      noTone(BUZZER_PIN);
      break;
    case 'A':
      display.println("ALERTE");
      digitalWrite(LED_PIN, (millis() / 300) % 2); // clignotement lent
      tone(BUZZER_PIN, 1000, 100);
      break;
    case 'D':
      display.println("DANGER");
      digitalWrite(LED_PIN, (millis() / 100) % 2); // clignotement rapide
      tone(BUZZER_PIN, 2000, 150);
      break;
  }
  display.display();
}
