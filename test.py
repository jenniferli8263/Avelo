import requests
import json

url = "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/station_status.json"

data = requests.get(url).json()

# Look at the first station
station = data["data"]["stations"][0]

print(json.dumps(station, indent=2))