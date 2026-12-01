"""The steps of test_learning.py. A step does one thing, checks the result and raises TestFailure if it is wrong."""
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime

from init_test_bundle import CLIENTS, PLATFORM
from learning_test.api import ApiError, TestFailure, wait_until
from learning_test.platform_api import PlatformApi

# The admin of the sandbox owns all Tools, see the README
USERNAME = "admin"
PASSWORD = "test"

# uniqueAppId in tool-imports/us130-hospital-readmission-federated-nn.json of the Learning-APIs
TOOL_UNIQUE_ID = "de70ee5d-1d92-46cf-9d4c-77cf96bc2498"
TOOL_INPUT = "data"
# The target column the Tool trains on
TARGET_COLUMN = "hospital_readmission"
# "Readmitted" in the US-130 schema (2026-04us130_diabetes_schema.json) of the datamodeler
READMISSION_ONTOLOGY_ID = "a72151fd-859b-5b6a-a752-039c0a541e29"
READMISSION_DATA_TYPE_ID = "b58ddb3f-5f6b-5cad-ae1b-842e9ca51859"
# The test checks the process, not the quality of the model
LOCAL_MAX_ITER = 5

MINUTE = 60
# The first start of the sandbox imports the schemas and data and builds the Tool
STARTUP_TIMEOUT = 20 * MINUTE
# The Platform releases a result after 5 minutes at the latest, even if a client did not answer
QUERY_TIMEOUT = 6 * MINUTE
IMPORT_TIMEOUT = 15 * MINUTE
# Clients reject a query that comes less than 3 seconds (--query-retry-time) after the last one
QUERY_PAUSE = 5
# Clients store the patients of a query in the background after they answered it
STORE_PATIENTS_PAUSE = 10
MODEL_UPLOAD_TIMEOUT = 2 * MINUTE

FAILED_STATUSES = ("ERROR", "STOPPED", "SHUTDOWN")
# The fields of ModelDTO the Platform stores, GET /model/{id} returns more
MODEL_FIELDS = ("id", "version", "createdAt", "updatedAt", "name", "uniqueModelId", "shortDescription",
                "longDescription", "publishStatus", "federatedAppId", "federatedAppVersionId")


@dataclass(frozen=True)
class Case:
    name: str
    platform_aggregates: bool


@dataclass(frozen=True)
class Sandbox:
    platform: PlatformApi
    tool: dict


@dataclass(frozen=True)
class Training:
    run_id: int
    experiment_id: int


def log(message):
    print(f"    {message}", flush=True)


def check(condition, message):
    if not condition:
        raise TestFailure(message)


# --- Connect ---

def connect(cases):
    """Logs in and waits until the sandbox finished its first start."""
    url = f"http://localhost:{PLATFORM['port']}"
    platform = PlatformApi(url, USERNAME, PASSWORD)

    log(f"Waiting for the Platform at {url}")
    supported = wait_until("the Platform, is the sandbox running (start_test_bundle.sh)?",
                           lambda: (platform.supports_platform_aggregator(),), 5 * MINUTE)[0]
    if any(case.platform_aggregates for case in cases):
        check(supported, "The Platform cannot aggregate, it was set up without --platform-aggregator")

    log(f"Waiting for {len(CLIENTS)} clients, the US-130 schema and the US-130 Tool")
    wait_until(f"{len(CLIENTS)} connected clients",
               lambda: len(platform.connected_clients()) >= len(CLIENTS), STARTUP_TIMEOUT)
    wait_until("the readmission variable of the US-130 schema",
               lambda: any(_is_readmission(v) for v in platform.queryable_variables()), STARTUP_TIMEOUT)
    tool = wait_until("the US-130 Tool to be built, see the logs of the global-learning-api",
                      lambda: _find_built_tool(platform), STARTUP_TIMEOUT)
    log(f"Ready, using the Tool {tool['name']} {tool['latestVersion']}")
    return Sandbox(platform, tool)


def _is_readmission(variable):
    return (variable["ontology"]["id"] == READMISSION_ONTOLOGY_ID
            and variable["dataType"]["id"] == READMISSION_DATA_TYPE_ID)


def _find_built_tool(platform):
    for tool in platform.tools():
        if tool["uniqueAppId"] == TOOL_UNIQUE_ID and tool.get("latestVersionId"):
            detail = platform.tool(tool["id"])
            if any(v["id"] == detail["latestVersionId"] and v.get("imageName") for v in detail["versions"]):
                return detail
    return None


# --- Query ---

def run_query(sandbox):
    """Queries "Hospital Readmission exists" until all clients have imported their patients, returns the query."""
    platform = sandbox.platform
    condition = {"ontologyId": READMISSION_ONTOLOGY_ID, "dataTypeId": READMISSION_DATA_TYPE_ID, "operator": "EXISTS"}
    # a group even for one condition, the dataset page of the project only understands groups
    query_id = platform.fire_new_query({
        "name": _test_name(),
        "description": "Hospital Readmission exists",
        "query": {"connectingOperator": "AND", "conditions": [condition]},
    })["id"]

    deadline = time.monotonic() + IMPORT_TIMEOUT
    previous = None
    while True:
        query = wait_until(f"the result of query {query_id}", lambda: _released_query(platform, query_id), QUERY_TIMEOUT)
        counts = sorted(r["count"] for r in platform.query_responses(query_id) if r.get("count"))
        log(f"Query {query_id}: {query['result']} patients, per client: {counts or 'none'}")
        # the same result twice: the clients are (most likely) not importing patients anymore, the counts are rounded
        if len(counts) >= len(CLIENTS) and counts == previous:
            break
        check(time.monotonic() < deadline,
              f"Not all {len(CLIENTS)} clients found a stable number of patients. They may still import their data, "
              "see the logs of their local-learning-api")
        previous = counts
        time.sleep(QUERY_PAUSE)
        query_id = platform.fire_query_again(query_id)["id"]

    check(query["result"] > 0, f"Query {query_id} found no patients")
    time.sleep(STORE_PATIENTS_PAUSE)
    return query


def _released_query(platform, query_id):
    query = platform.query(query_id)
    return query if query["hasResult"] else None


# --- Project ---

def create_project(sandbox, query, rounds):
    """Creates a project with all variables as dataset and a workflow that trains the Tool on it."""
    platform = sandbox.platform
    project_id = platform.create_project({
        "name": _test_name(),
        "description": "Created by test_learning.py",
        "queryId": query["id"],
    })["id"]
    _set_dataset(platform, project_id)
    _set_workflow(platform, project_id, sandbox.tool, rounds)
    # the workflow must not have replaced the dataset or the other way around
    project = platform.project(project_id)
    check(project["queryId"] == query["id"], f"Project {project_id} lost its query")
    check((project.get("exportConfig") or {}).get("features"), f"Project {project_id} lost its dataset")
    check(project.get("workflowId"), f"Project {project_id} lost its workflow")
    return project


def _set_dataset(platform, project_id):
    features = build_features(platform.schema_variables(READMISSION_ONTOLOGY_ID))
    names = [feature["name"] for feature in features]
    check(TARGET_COLUMN in names, f"The dataset has no column {TARGET_COLUMN}, only: {', '.join(names)}")

    project = platform.project(project_id)
    project["exportConfig"] = {
        "appBased": False,
        "wideFormat": True,
        "joinFields": ["PATIENT_ID"],
        "duplicatePolicy": "KEEP_FIRST",
        "features": features,
    }
    platform.update_project(project)

    saved = platform.project(project_id)["exportConfig"]
    check(saved["wideFormat"] and saved["joinFields"] == ["PATIENT_ID"] and saved["duplicatePolicy"] == "KEEP_FIRST"
          and [feature["name"] for feature in saved["features"]] == names,
          f"The dataset of project {project_id} was not saved correctly")
    log(f"Project {project_id}: dataset with {len(features)} columns")


def build_features(variables):
    """One column per variable, named like "add all" in the dataset page (dataset-builder-page.component.ts)."""
    features = []
    names = set()
    seen = set()
    for variable in variables:
        ontology, data_type = variable.get("ontology"), variable.get("dataType")
        if not ontology or not data_type:
            continue
        key = (ontology["id"], data_type["id"])
        if key in seen:
            continue
        seen.add(key)
        name = _column_name((ontology.get("names") or [ontology["id"]])[0], data_type["name"], names)
        names.add(name)
        features.append({
            "name": name,
            "order": len(features),
            "allowedDataIds": [{"globalOntologyId": ontology["id"], "globalDataTypeId": data_type["id"]}],
            "targetDatatypeId": data_type["id"],
        })
    return features


def _column_name(ontology_name, data_type_name, existing):
    name = _snake_case(ontology_name)
    if name not in existing:
        return name
    combined = name = _snake_case(f"{ontology_name}_{data_type_name}")
    counter = 2
    while name in existing:
        name = f"{combined}_{counter}"
        counter += 1
    return name


def _snake_case(name):
    name = re.sub(r"([a-z])([A-Z])", r"\1_\2", name.strip())
    return re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower() or "feature"


def _set_workflow(platform, project_id, tool, rounds):
    hyper_params = {**default_hyper_params(tool), "federated_rounds": rounds, "local_max_iter": LOCAL_MAX_ITER}
    # same structure and ids as in the workflow editor (workflow.service.ts and workflow.helper.ts)
    input_id, node_id = str(uuid.uuid4()), str(uuid.uuid4())
    workflow = platform.create_workflow(project_id)
    workflow["name"] = _test_name()
    workflow["description"] = "Created by test_learning.py"
    workflow["inputs"] = [{
        "nodeId": input_id,
        "name": "input-data",
        "description": "This dataset will be the data provided via the Data tab.",
        "type": "CSV",
        "mode": "TRAINING",
        "hasHeader": True,
        "delimiter": ",",
        "required": True,
        "position": {"x": 0, "y": 0},
    }]
    workflow["nodes"] = [{
        "nodeId": node_id,
        "federatedAppId": tool["id"],
        "federatedAppVersionId": tool["latestVersionId"],
        "appVersion": tool["latestVersion"],
        "imageName": tool["imageName"],
        "hyperParams": hyper_params,
        "position": {"x": 400, "y": 0},
    }]
    workflow["connections"] = [{
        "outputId": f"INPUT_NODE_{input_id}",
        "inputId": f"app_{node_id}_input_{TOOL_INPUT}",
        # not isInputConnection, the API drops the "is"
        "inputConnection": True,
        "inputNodeId": node_id,
        "inputConfigName": TOOL_INPUT,
    }]
    platform.update_workflow(workflow)

    saved = platform.workflow(workflow["id"])
    check([node["federatedAppVersionId"] for node in saved["nodes"]] == [tool["latestVersionId"]]
          and saved["nodes"][0]["hyperParams"] == hyper_params
          and [(c["inputConnection"], c["inputNodeId"]) for c in saved["connections"]] == [(True, node_id)],
          f"Workflow {workflow['id']} was not saved correctly")
    log(f"Project {project_id}: workflow with the Tool, {rounds} rounds")


def default_hyper_params(tool):
    """The values the workflow editor shows (app-run-hyperparameter.component.ts)."""
    params = {}
    for param in tool["appConfig"]["hyperparams"]:
        value = param.get("default")
        if value is not None and param["type"] == "INTEGER":
            value = int(value)
        elif value is not None and param["type"] == "FLOAT":
            value = float(value)
        params[param.get("variableName") or param["name"]] = value
    return params


# --- Training ---

def run_training(sandbox, project, case, timeout):
    """Trains a public model with all clients. Stops the training again if anything goes wrong."""
    platform, project_id = sandbox.platform, project["id"]
    run = platform.create_training(project_id, {
        "name": f"{_test_name()} ({case.name})",
        "description": "Created by test_learning.py",
        "modelNeedToBePublic": True,
        "platformIsCoordinator": case.platform_aggregates,
    })
    run_id = run["id"]
    try:
        _train(platform, project_id, run_id, case, time.monotonic() + timeout)
    except BaseException:  # also for Ctrl+C
        _stop_training(platform, project_id, run_id)
        raise
    return Training(run_id, run["experiment"]["id"])


def _train(platform, project_id, run_id, case, deadline):
    log(f"Training {run_id}: waiting for {len(CLIENTS)} clients to accept")

    # READY is not enough, the sandbox reaches it with the first client
    def all_accepted():
        run = _find_run(platform, project_id, run_id)
        ready = run["experiment"]["status"] == "READY" and len(run["participants"]) >= len(CLIENTS)
        return run if ready else None

    run = wait_until(f"{len(CLIENTS)} clients to accept training {run_id}. Do all clients have data and accept "
                     "trainings automatically?", all_accepted, deadline - time.monotonic())
    check(run["experiment"]["modelCanBePublic"] is True, f"The model of training {run_id} cannot be public")

    log(f"Training {run_id}: started")
    platform.start_training(project_id, run_id)

    def finished():
        run = _find_run(platform, project_id, run_id)
        return run if run["experiment"]["status"] == "FINISHED" else None

    run = wait_until(f"training {run_id} to finish", finished, deadline - time.monotonic())
    participants = run["participants"]
    check(len(participants) == len(CLIENTS) and all(p["stepStatus"] == "FINISHED" for p in participants),
          f"Not all clients finished: {_describe(run)}")
    coordinators = sum(p["coordinator"] for p in participants)
    expected = 0 if case.platform_aggregates else 1
    check(run["experiment"]["platformIsCoordinator"] == case.platform_aggregates and coordinators == expected,
          f"Wrong aggregator, expected {expected} client(s) to aggregate: {_describe(run)}")
    log(f"Training {run_id}: finished, aggregated by {'the Platform' if case.platform_aggregates else 'a client'}")


def _find_run(platform, project_id, run_id):
    run = next((r for r in platform.trainings(project_id) if r["id"] == run_id), None)
    check(run, f"Training {run_id} disappeared from project {project_id}")
    check(run["experiment"]["status"] not in FAILED_STATUSES, f"Training {run_id} failed: {_describe(run)}")
    return run


def _describe(run):
    participants = [f"{p['participantId']}: {p['status']}/{p['stepStatus']}, coordinator: {p['coordinator']}"
                    for p in run["participants"]]
    steps = [f"{s.get('status')} {s.get('failure') or ''}".strip() for s in run.get("steps") or []]
    return (f"training {run['experiment']['status']}, run {run['status']}, steps [{'; '.join(steps)}], "
            f"clients [{'; '.join(participants)}]")


def _stop_training(platform, project_id, run_id):
    """Best effort, the error that led here is more important."""
    try:
        run = next((r for r in platform.trainings(project_id) if r["id"] == run_id), None)
        if run and run["experiment"]["status"] not in (*FAILED_STATUSES, "FINISHED"):
            platform.stop_training(project_id, run_id)
            log(f"Training {run_id}: stopped")
    except Exception as e:
        log(f"WARNING: could not stop training {run_id}, please stop it in the Platform UI: {e}")


# --- Model ---

def check_model(sandbox, training):
    """Checks that the Platform has the files of the trained model, returns the model."""
    platform = sandbox.platform
    # the model can arrive shortly after the training finished
    model_id, files = wait_until(f"the model of training {training.run_id}",
                                 lambda: _find_model_files(platform, training), MODEL_UPLOAD_TIMEOUT)
    for file in files:
        size = platform.model_file_size(file["id"])
        check(size > 0, f"File {file['id']} of model {model_id} is empty")
        log(f"Model {model_id}: file {file['id']} has {size} bytes")
    return platform.model(model_id)


def _find_model_files(platform, training):
    try:
        version = platform.model_version_of_training(training.experiment_id)
    except ApiError as e:
        if e.status == 404:
            return None
        raise
    model = platform.model(version["modelId"])
    files = [file for v in model["modelVersions"] for sub in v["subModels"] or []
             if sub["federatedExperimentId"] == training.experiment_id for file in sub["files"] or []]
    return (model["id"], files) if files else None


def publish_model(sandbox, model):
    """Publishes the model, the Platform refuses this if a client did not agree to a public model."""
    platform = sandbox.platform
    # the Platform can add a training to a model that is published already, e.g. by an earlier case
    already_published = model["publishStatus"] == "PUBLISHED"
    platform.update_model({
        **{field: model.get(field) for field in MODEL_FIELDS},
        "shortDescription": "Created by test_learning.py",
        "longDescription": "Trained by test_learning.py to test the sandbox, not for real use.",
        "publishStatus": "PUBLISHED",
    })
    status = platform.model(model["id"])["publishStatus"]
    check(status == "PUBLISHED", f"Model {model['id']} is {status} after publishing it")
    log(f"Model {model['id']}: published{' again, it already was before' if already_published else ''}")


def _test_name():
    return f"test_learning {datetime.now():%Y-%m-%d %H:%M:%S}"
