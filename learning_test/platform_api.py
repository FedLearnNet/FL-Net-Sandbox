"""The calls of the Platform (Global Learning API) the test needs, one function per call and without any checks."""
from learning_test.api import Api

TRAINING = "/project/{project_id}/experiment/federated"


class PlatformApi:
    def __init__(self, url, username, password):
        # the Keycloak client the FL-Net clients log in with as well, its tokens are valid for the Platform API
        self._api = Api(f"{url}/api", f"{url}/auth/realms/FLNet-Platform/protocol/openid-connect/token",
                        "fl-net-clients", username, password)

    # --- Network and tools ---

    def connected_clients(self):
        return self._api.get("/query/clients")

    def supports_platform_aggregator(self):
        return self._api.get("/project/platform-aggregator-supported")

    def tools(self):
        return self._api.get("/apps")

    def tool(self, tool_id):
        return self._api.get(f"/apps/{tool_id}")

    # --- Data modeler ---

    def queryable_variables(self):
        return self._api.get("/data-modeler/query/queryable")

    def schema_variables(self, ontology_id):
        """All variables of the schemas that contain this ontology, like in the dataset page of a project."""
        return self._api.get(f"/data-modeler/ontology/{ontology_id}/schema-siblings")

    # --- Query ---

    def fire_new_query(self, query):
        return self._api.post("/query/fire", query)

    def fire_query_again(self, query_id):
        """Runs the query as a new version with its own id."""
        return self._api.post(f"/query/{query_id}/fire")

    def query(self, query_id):
        return self._api.get(f"/query/{query_id}")

    def query_responses(self, query_id):
        return self._api.get(f"/query/{query_id}/systems")

    # --- Project and workflow ---

    def create_project(self, project):
        return self._api.post("/project", project)

    def project(self, project_id):
        return self._api.get(f"/project/{project_id}")

    def update_project(self, project):
        return self._api.put(f"/project/{project['id']}", project)

    def create_workflow(self, project_id):
        return self._api.post("/workflow", {"projectId": project_id})

    def workflow(self, workflow_id):
        return self._api.get(f"/workflow/{workflow_id}")

    def update_workflow(self, workflow):
        return self._api.put(f"/workflow/{workflow['id']}", workflow)

    # --- Federated training ---

    def create_training(self, project_id, training):
        return self._api.post(TRAINING.format(project_id=project_id), training)

    def trainings(self, project_id):
        return self._api.get(TRAINING.format(project_id=project_id))

    def start_training(self, project_id, run_id):
        return self._api.put(f"{TRAINING.format(project_id=project_id)}/{run_id}/start")

    def stop_training(self, project_id, run_id):
        return self._api.put(f"{TRAINING.format(project_id=project_id)}/{run_id}/stop")

    # --- Model ---

    def model_version_of_training(self, experiment_id):
        return self._api.get(f"/model/experiment/federated/{experiment_id}")

    def model(self, model_id):
        return self._api.get(f"/model/{model_id}")

    def update_model(self, model):
        return self._api.put(f"/model/{model['id']}", model)

    def model_file_size(self, file_id):
        """Downloads the file and returns its size in bytes."""
        return self._api.download_size(f"/model/sub/file/{file_id}/download")
