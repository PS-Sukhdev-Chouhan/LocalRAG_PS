#################################################################################################################################################################
###############################   1.  IMPORTING MODULES AND INITIALIZING VARIABLES   ############################################################################
#################################################################################################################################################################

from dotenv import load_dotenv
import os
import requests
import pandas as pd
import glob
import runpy

pd.options.mode.chained_assignment = None

load_dotenv()

# Reuse the local file loader when local mode is selected. In web mode this
# script continues to use the Bright Data dataset API below.
if os.getenv("DATA_SOURCE", "web").strip().lower() == "local":
    runpy.run_path("1_scraping_wikipedia_free.py", run_name="__main__")

api_key = os.getenv('BRIGHTDATA_API_KEY')
snapshot_storage_file = os.getenv("SNAPSHOT_STORAGE_FILE")
dataset_storage_folder = os.getenv("DATASET_STORAGE_FOLDER")

missing_settings = [
    name for name, value in {
        "BRIGHTDATA_API_KEY": api_key,
        "SNAPSHOT_STORAGE_FILE": snapshot_storage_file,
        "DATASET_STORAGE_FOLDER": dataset_storage_folder,
    }.items()
    if not value
]
if missing_settings:
    raise RuntimeError(
        "Missing required .env setting(s): " + ", ".join(missing_settings)
    )


def raise_for_api_error(response):
    try:
        response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        raise RuntimeError(
            f"Bright Data API returned HTTP {response.status_code}: "
            f"{response.text[:500]!r}"
        ) from exc

###############################   HEADERS (DON'T CHANGE)   #######################################################################################################
headers = {
    'Authorization': 'Bearer ' + api_key,
    'Content-Type': 'application/json',
}

headers_status = {
    'Authorization': 'Bearer ' + api_key,
}

keywords = pd.read_excel("keywords.xlsx")

#################################################################################################################################################################
###############################   2.  IF SnapshotID IS NOT SET IN .XLSX FILE, TRIGGER CREATION OF THE SNAPSHOT   ################################################
#################################################################################################################################################################

file_exists = os.path.isfile(snapshot_storage_file)


if not file_exists:

    params = {
        "dataset_id": "gd_lr9978962kkjr3nx49",
        "include_errors": "true",
        "type": "discover_new",
        "discover_by": "keyword",
    }

    json_data = []

    for ind in keywords.index:

        json_data.append({"keyword":keywords.loc[ind, "Keyword"],"pages_load":str(keywords.loc[ind, "Pages"])})

    response = requests.post(
        'https://api.brightdata.com/datasets/v3/trigger',
        params=params,
        headers=headers,
        json=json_data,
        timeout=60,
    )
    raise_for_api_error(response)

    try:
        result = response.json()
    except requests.exceptions.JSONDecodeError as exc:
        raise RuntimeError(
            "Bright Data returned a successful response that was not valid JSON: "
            f"{response.text[:500]!r}"
        ) from exc

    if not isinstance(result, dict) or not result.get("snapshot_id"):
        raise RuntimeError(
            "Bright Data response did not include a snapshot_id: "
            f"{response.text[:500]!r}"
        )

    with open(snapshot_storage_file, "w", encoding="utf-8") as f:
        f.write(str(result["snapshot_id"]))


else:

#################################################################################################################################################################
###############################   3.  IF SnapshotID IS SET, GET BACK THE CRAWLED DATA   #########################################################################
#################################################################################################################################################################


###############################   CHECK WHETHER ALL WEBSITES ARE CRAWLED   #######################################################################################

    files = glob.glob(os.path.join(dataset_storage_folder, "*"))

    for f in files:
        os.remove(f)



    with open(snapshot_storage_file, "r", encoding="utf-8") as f:
        snapshot_id = f.read().strip()
    if not snapshot_id:
        raise RuntimeError(f"Snapshot ID file is empty: {snapshot_storage_file}")

    response = requests.get(
        'https://api.brightdata.com/datasets/v3/progress/' + snapshot_id,
        headers=headers_status,
        timeout=60,
    )
    raise_for_api_error(response)
    
    status = response.json()['status']

    print("status")
    print(status)


    snapshot_ready = False

    if(status == "ready"):
        print("Snapshot is ready")
        snapshot_ready = True
    else:
        print("Snapshot is NOT READY YET")


    print("")

###############################   IF ALL WEBSITES ARE READY, FETCH DATA AND WRITE TO FILES   ######################################################################

    if snapshot_ready:
        print("== > All articles are ready - start writing data to datasets directory")


        response = requests.get(
            'https://api.brightdata.com/datasets/v3/snapshot/' + snapshot_id,
            headers=headers,
            timeout=60,
        )
        raise_for_api_error(response)

        os.makedirs(dataset_storage_folder, exist_ok=True)

        with open(os.path.join(dataset_storage_folder, "data.txt"), "wb") as f:
            f.write(response.content)

    else:
         print("== > Not all articles are scraped yet - try again in a few minutes")
