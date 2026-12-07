# SafeSense

Mini-projet IoT de sécurité industrielle sur ESP32 — surveillance en continu d'une zone/machine et classification du niveau de risque (**Normal / Alerte / Danger**) par Machine Learning, avec dashboard de supervision en temps réel.

Réalisé dans le cadre du sujet *"Étude et Développement des Systèmes Intelligents pour Applications IoT"* — ENET'Com (2026-2027), encadré par Mme Houda Daoud et Mlle Najwa Wannassi.

## Fonctionnement

Le système combine trois sous-scénarios de sécurité industrielle :
- **Détection d'intrusion** dans la zone de sécurité d'une machine (distance)
- **Surveillance vibratoire** à visée de maintenance prédictive (vibration anormale)
- **Détection de fuite de gaz** à proximité de la machine

## Matériel

| Composant | Rôle | Broche / Adresse |
|---|---|---|
| ESP32-WROOM-32 (ESP32 Dev Module) | Unité centrale | — |
| HC-SR04 | Distance (détection d'intrusion) | TRIG = GPIO5, ECHO = GPIO18 |
| MPU-9250 | Accélération / vibration | I2C 0x68 (SDA = GPIO21, SCL = GPIO22) |
| Flying Fish | Détection de gaz | GPIO19 *(GPIO27 selon câblage réel)* |
| Écran OLED SSD1306 | Affichage de l'état | I2C 0x3C (bus partagé avec le MPU-9250) |
| Buzzer | Alerte sonore | GPIO4 |
| LED | Indicateur visuel | GPIO2 *(GPIO23 selon câblage réel)* |

⚠️ Le signal Echo du HC-SR04 sort en 5V : un pont diviseur de tension (1kΩ/2kΩ) est obligatoire sur l'Echo pour protéger l'ESP32 (GPIO tolérants 3.3V uniquement).

## Architecture

**PC-in-the-loop** : l'ESP32 envoie en continu les lectures brutes au PC via le port série (115200 bauds, format CSV `distance,vibration,presence`) ; le PC exécute le modèle Scikit-learn entraîné et renvoie le niveau de risque prédit (`N`/`A`/`D`), qui pilote l'écran OLED, la LED et le buzzer. Une sécurité (`PC_TIMEOUT_MS = 5000`) force le niveau "Danger" si le PC ne répond plus, pour garder le système sûr en cas de panne/déconnexion.

## Fichiers

| Fichier | Rôle |
|---|---|
| `safesense.ino` | Firmware ESP32 (Arduino IDE) — lecture capteurs, protocole série, pilotage OLED/LED/buzzer |
| `dashboard.py` | Dashboard web temps réel (Streamlit) — lit le port série, exécute la prédiction, renvoie le code à l'ESP32, affiche l'interface |
| `risk_model.joblib` | Modèle de classification entraîné (pipeline Scikit-learn avec StandardScaler) |
| `live_predict.py` | Notebook d'entraînement exporté (génération dataset, comparaison de modèles, export du modèle) |

## Lancer le dashboard

```bash
pip install --upgrade streamlit pandas joblib scikit-learn plotly pyserial
python -m streamlit run dashboard.py
```

Si l'ESP32 n'est pas détecté sur le port série configuré (`SERIAL_PORT` dans `dashboard.py`), le dashboard bascule automatiquement en **mode simulation** (données générées aléatoirement) pour permettre de tester l'interface et le modèle sans matériel.

## Modèle IA

Dataset synthétique (~1000 lignes, génération par règles avec bruit réaliste) en attendant la collecte de données réelles. Trois modèles comparés (Random Forest, Régression logistique, KNN), chacun dans un pipeline avec standardisation. Le modèle retenu n'est pas celui avec la meilleure accuracy globale, mais celui avec le meilleur **recall sur la classe Danger** — dans un système de sécurité, un faux négatif sur un vrai danger est plus grave qu'une fausse alerte.

## Limites et perspectives

- Dataset actuellement synthétique ; la collecte de données réelles via le protocole série est en cours
- Validation croisée (GridSearchCV) non encore mise en œuvre
- Perspective : logique de décision embarquée directement sur l'ESP32 pour un système autonome sans PC
