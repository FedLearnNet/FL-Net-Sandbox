# Purpose
These deployments are intended for testing out a complete FL-Net Network on one single machine.
- If you're a developer and want to end-to-end test before contributing any bigger code changes
- If you're interested in FL-Net and want to try it out with dummy data and full admin access

# Quickstart
If you just want to try it out with default settings:
```bash
python3 init_test_bundle.py # just needs python3, no non stdlib packages required. Downloads the SapBERT model (~440 MB) if missing
sh start_test_bundle.sh
```
Then open the Platform UI at http://localhost:8250 and the two clients at http://localhost:8251 and http://127.0.0.1:8252 (Do NOT use localhost for the second client or the authentication for that client won't work). The Platform has the admin user `admin` with password `test`, the clients have the user `test` with password `test`. All Tools are owned by the admin user.
Wait a few minutes until the example Tool, the Schemas and the cohorts of the clients appear.

If you want to try out the federated learning, you can use the suggested [example FL workflow](#example-fl-workflow).

# Intended developer Flow 
## Prerequisites
- Docker and Docker Compose, Python 3 and curl on your machine.
- Internet access and ~440 MB of disk space for the SapBERT model: it is not part of this repository, `init_test_bundle.py` downloads it to `data/sapbert/sapbert.onnx` if it is missing and verifies its checksum.
- Build the docker image for each service you changed. The building depends on the repo, helepr scripts may be available.
**Important: You can give these images any name, but end their name with `:testingtag` or `:tmptag`, e.g. `locallearning:testingtag`. The `start_test_bundle.sh` script tries to pull any image without the these suffixes.**

## 1. Prepare the platform and clients
You need to prepare the docker images of the services you changed and want to test.
Simply:
1. Build the images using the `dev_scripts/build_local_docker_image.sh` script in the repo of the service you changed. This will build the image and tag it with correctly with `:testingtag`.
2. Edit the `overrides/images_used.env` file in this directory to point to the images you built. 
There should be a commented out line for each image if built locally. Uncomment that line and comment out the line pointing to the `:staging` image.

Example:
```
#ORCH_API_IMAGE=ghcr.io/fedlearnnet/orchestration-api/orch-api:staging
ORCH_API_IMAGE=orch-api:testingtag
```

3. Generate the deployments (`platforms/test`, `clients/c1`, `clients/c2`) with the flnet CLI:
`python3 init_test_bundle.py`
It installs the `staging` release of the CLI into `bin/` (use `FLNET_BIN=/path/to/flnet` for e.g. a local CLI
build), runs `flnet platform init` and `flnet client init` and applies the testing changes from `overrides/`.
Only needed once, again after the CLI changed. If deployments already exist it deletes them including all
their data (docker volumes) after you confirmed.

## 2. Start the platform and clients
`sh start_test_bundle.sh`
Further information about the deployments of the testing bundle:
```
Platform + client urls:
Platform: http://localhost:8250
Client 1: http://localhost:8251
Client 2: http://127.0.0.1:8252

Platform + client credentials:
Username: admin
Password: test

Username: test
Password: test

All Tools are owned by the admin user
```
*Client 2 runs on `127.0.0.1` instead of `localhost` on purpose: browsers share cookies across ports of the same host, so two clients on `localhost` would overwrite each other's login session (backend-for-frontend session and Keycloak SSO cookies) and log each other out. Don't open client 2 via `localhost:8252`.*

## 3. Data on the platform and clients (automatic)
### Platform
- The Platform's datamodeler imports ontologies, datatypes and schemas, including the US-130 schema.
- The Platform imports and builds the US-130 NN Tool.

### Clients
- Each client creates the cohort "US 130 Schema" (owned by the `test` user), imports the connector `import_data_handling/us-130_connector.json` and runs it with its data file (`clinic_001.csv` on client 1, `clinic_002.csv` on client 2, set in `CLIENTS` of `init_test_bundle.py`).
Each client will hold ~700 patients. Each cohort will have automatic training access for ALL Tools.

The clients wait 1 minute after their start before creating the cohort (`flnet.auto-subscribe.delay=PT1M` in
`overrides/client.override.yml`), so the Platform's datamodeler has finished importing the schemas; Sometimes it may create the cohort based on a half-imported schema, which will fail the auto import. The easiest is to then delete the cohort in the frontend and restart the relevant clients local learning api, that will retrigger the import.

*The whole initial setup might take some time (5-10 minutes), you can watch the logs of the `global-learning-api` for the Tool building process and the `local-learning-api` for the data import process. After this process is completed you can restart also with updated service images and the data will be immediately available due to the persistent volumes used.*

## 4. Iterative development
Generally, use this to test whatever you are developing or want to test. The flow should be the same as if this was a production deployment, so what you do here depends on your changes and what you want to test/try out.

If you updated the image of a service, you can restart the testing bundle with `sh start_test_bundle.sh` again. The data and tools will be preserved, so you can immediately test your changes.
Furthermore, any compose command works as usual from within a deployment directory (`platforms/test`, `clients/c1`, `clients/c2`), e.g. in `clients/c1`:

`docker compose up -d`, `docker compose logs -f local-learning-api`, `docker compose down -v`

The services are defined in `docker-compose.base.yml`, the unmodified output of the flnet CLI. The `docker-compose.yml` next to it (copied from `overrides/*.compose.yml`) only includes that file merged with the testing-bundle override `overrides/*.override.yml`, together with the deployment's `.env` and the shared `overrides/images_used.env`, so the images set there are used without passing `--env-file`.

**Don't change anything in `platforms/` or `clients/`:** they are generated by `init_test_bundle.py` and not committed. Put testing changes into `overrides/` (compose overrides, wrapper templates, `images_used.env`, Keycloak users in `realm-users/`) or the CLI flags into `init_test_bundle.py`, then run it again.

*The OIDC of the local learning API might spam quite a bit of failures while the global Keycloak is not yet ready, but it should work after a few seconds.*

### Example FL workflow
The following FL project is used for testing and should work. If your changes break this, please do not merge them.
1. Go to the Platform UI (localhost:8250) and run a query. You can use `Hospital Readmission exists`.
*Sometimes it takes a while to load the available variables, if there's nothing to select from, reopen the query page.*
2. Create a FL project based on that query (Training tab):
- For the dataset get all variables (there's a button for that), make sure to pivot to wide format joining on patient_id, use keep first as duplicate handling. *Make sure to click the save button.*
- Add the US130-Hospital Readmission Federated NN Tool and connect the `csv input-data` into that Tool. Make sure to click on the gear icon of the tool to save the hyperparameters (the default ones work).
*Make sure to click the save button!*

### Automated learning test
`test_learning.py` runs this workflow automatically (only Python 3 is needed). Start the sandbox first:
```bash
python3 test_learning.py                  # all cases
python3 test_learning.py --case platform  # only one case, see --help for all options
```
It can be started right after `start_test_bundle.sh`, it waits until the schemas, the Tool and the data are ready. Then it:
1. Runs the query `Hospital Readmission exists` until both clients find patients and the result stays the same. The counts are rounded, so this can't fully rule out that a client is still importing.
2. Creates a project with all variables as dataset (wide format, joined on the patient id, keep first) and the US-130 Tool in its workflow.
3. Runs these cases one after the other:

   | Case | Aggregator |
   |---|---|
   | `platform` | the Platform |
   | `client` | a client, chosen at random by the Platform |

   Each one trains a public model with both clients, checks who aggregated, that the files of the model arrived on the Platform and that the model can be published.
   The Platform can add several trainings to the same model. If that model is already published, the script publishes it again and says so.

The exit code is `0` if all cases passed, otherwise `1` (`2` for invalid options). If a training fails, times out or you press Ctrl+C, the script stops the training it started, but no others. It only trains a few rounds, so the results say nothing about the quality of the model. Private models and predictions are not tested yet.

The queries, projects and published models stay in the sandbox, so you can look at them in the Platform UI. They are all named or described with `test_learning`, except for the name of the model.

**Adding a test:**
- `learning_test/platform_api.py`: add the API calls.
- `learning_test/steps.py`: add a step that uses them and checks the result with `check(...)`. Use `wait_until(...)` for anything that takes time.
- `test_learning.py`: call the step in `run_test` or `run_case`. For another variant of the training, add it to `CASES`.

`learning_test/api.py` handles the login and the requests and usually doesn't need to be changed. It refuses to send anything to other machines.

### Testing changes to the Tool API
Please try to avoid changing the Tool API (pyfedappwrap) if possible.
If you have to, make your changes in a clone of [Python-Tool-API](https://github.com/FedLearnNet/Python-Tool-API)
next to this repo (folder `Python-Tool-API` or `local-global-tool-api`) and, after the Platform built the Tool, run:
```bash
sh build_and_push_custom_toolapi.sh
```
It builds a base image with your changes, builds the US-130 Tool on top of it (cloning
[FL-Net-Tool-US-130-FL-NN](https://github.com/FedLearnNet/FL-Net-Tool-US-130-FL-NN) next to this repo if missing) and
replaces the Tool image the Platform built in the sandbox registry. If the registry holds several tags of the Tool,
pass the one to replace as argument.
- The Platform and the clients pull the Tool image before every run, so no restart is needed after a push.
- A rebuild of the Tool by the Platform (e.g. after `init_test_bundle.py`) overwrites the image, so push again afterwards.
- The script only covers US-130. Other Tools work the same way, see the script; `curl -s localhost:8250/v2/_catalog` lists their repositories.


# Disclaimer
This testing bundle uses third-party data and models only for testing purposes. All credit goes to their original authors. The bundle is not affiliated with or endorsed by them.

## Dataset: Diabetes 130-US Hospitals for Years 1999-2008
The test data used to fill the clients (see `import_data_handling/`) comes from the *Diabetes 130-US Hospitals for Years 1999-2008* dataset from the UCI Machine Learning Repository, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Dataset: https://archive.ics.uci.edu/dataset/296/diabetes+130-us+hospitals+for+years+1999-2008
- Clore, J., Cios, K., DeShazo, J., & Strack, B. (2014). *Diabetes 130-US Hospitals for Years 1999-2008* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5230J
- Strack, B., DeShazo, J. P., Gennings, C., Olmo, J. L., Ventura, S., Cios, K. J., & Clore, J. N. (2014). Impact of HbA1c Measurement on Hospital Readmission Rates: Analysis of 70,000 Clinical Database Patient Records. *BioMed Research International*, 2014, 781670. https://doi.org/10.1155/2014/781670

## Embedding model: SapBERT
The embedding model mounted into the platform (`data/sapbert/`) is an ONNX export of SapBERT by the Cambridge Language Technology Lab.
- Repository: https://github.com/cambridgeltl/sapbert
- Liu, F., Shareghi, E., Meng, Z., Basaldella, M., & Collier, N. (2021). Self-Alignment Pretraining for Biomedical Entity Representations. In *Proceedings of the 2021 Conference of the North American Chapter of the Association for Computational Linguistics: Human Language Technologies* (pp. 4228–4238). https://aclanthology.org/2021.naacl-main.334
