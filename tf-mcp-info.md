Terraform MCP server overview
Learn about the Terraform model context protocol (MCP) server and how it can help you write Terraform configuration using AI.

The Terraform Model Context Protocol (MCP) server enhances AI models with real-time access to current Terraform provider documentation, modules, and policies from the Terraform registry. This ensures AI-generated Terraform configurations use accurate, up-to-date information rather than potentially outdated training data.

Note

This feature is currently in beta. Do not use beta functionality in production environments.

What is the Terraform MCP server?
The Model Context Protocol (MCP) is an open standard that enables AI models to securely connect with external tools, applications, and data sources. MCP allows AI models to access information beyond their training data, providing more current and accurate responses.

The Terraform MCP server implements this protocol specifically for Terraform development, offering several key benefits:

Real-time accuracy: Access current provider documentation instead of relying on potentially outdated training data
Terraform Registry Integration: Direct integration with public Terraform Registry APIs for providers, modules, and policies
HCP Terraform & Terraform Enterprise Support: Full workspace management, organization/project listing, and private registry access
Workspace Operations: Create, update, delete workspaces with support for variables, tags, and run management
AI enhancement: Enables more accurate and actionable Terraform configuration generation
How it works
When you connect an AI model to the Terraform MCP server, the model gains access to specialized tools that can perform the following actions:

Search and retrieve current provider documentation
Access module information, including inputs, outputs, and examples
Find Sentinel policies for governance and compliance
HCP Terraform or TFE organization and workspace lists
HCP Terraform or TFE workspace, variables, tags, variable set create, read, update and delete operations
The AI model uses these tools automatically when you ask questions about Terraform configuration, ensuring responses are based on the most current information available.

Deployment architecture
The deployment architecture for running an MCP server includes the following components:

AI model: A trained algorithm and large dataset that recognizes patterns, makes predictions, and performs tasks with minimal human intervention.
MCP host: AI application or environment in a language model performs AI-driven tasks that operate the MCP client, such as Claude Desktop.
MCP client: An interface that discovers MCP server tools and translates model prompts into executable actions so that the MCP host can communicate with the MCP server.
MCP server: A service that the MCP client calls to execute various tools, resources, and prompts. It provides a server or tool manifest for allowing the model to dynamically discover available capabilities.
MCP tool: A server-defined executable function or operation, such as plan or apply operations in Terraform, with defined inputs and outputs callable by clients.
MCP transport: Handles the underlying communication of how messages are sent and received over the JSON-RPC 2.0 protocol. The stdio transport allows the MCP server to invoke tools directly using the standard input/output pipe. The streamable HTTP transport exposes a local server, such as 127.0.0.1:8080, to receive and respond to MCP tool calls.
Additional resources
Terraform MCP server repository: For source code, issues and contributions.
Terraform MCP server releases: Provides links for downloading prebuilt binaries.


Deploy the Terraform MCP server
The Terraform Model Context Protocol (MCP) server enables AI models to generate Terraform configuration using up-to-date information from the Terraform Registry. This page explains how to install, configure, and integrate the MCP server with your AI client.

Overview
The Terraform MCP server is a specialized service that provides AI models with access to current Terraform provider documentation and module information. You can deploy the server to the following environments:

Local deployment: Run the server on your workstation using stdio mode for direct communication through standard input/output
Remote deployment: Run the server on a remote instance using streamable-http mode for network-based communication
Secure configuration
Implement the following recommendations to securely deploy the MCP server:

Hosting: We recommend running the MCP Server locally at 127.0.0.1 through the STDIO or HTTP Streamable transport protocol to limit publicly exposing your Terraform environment. The default transport is set to STDIO. If you host the service remotely, we recommend implementing additional security controls at the application and network layers.
CORS: By default, Terraform MCP server runs in strict CORS (cross-origin request) mode and the allowed origins are empty. As a result, all cross-origin requests are blocked unless the server is explicitly configured to allow them. Exercise caution when you need to change allowed origins list.
Terraform authentication: The TFE_SKIP_VERIFY option is enabled by default. We recommend keeping the option enabled so that communication with your Terraform environment is encrypted. We also recommend limiting the permissions of the TFE_TOKEN used to authenticate as described in the Terraform documentation. Refer to API tokens for more information.
Rate limiting: We recommend setting up global and per-session rate limits to prevent the server or dependent resources from becoming overloaded through excessive requests.
TLS: When making your MCP server accessible remotely, we recommend adding a TLS certificate to protect in-transit communication through the wire.
Installation methods
Choose from three installation options based on your environment and preferences:

Method	Best for	Requirements
Docker	Most users, consistent environments	Docker Engine v20.10.21+ or Docker Desktop v4.14.0+. Refer to the Docker documentation for installation instructions.
Compiled binary	Lightweight deployments, specific OS needs	Compatible operating system
Source installation	Development, customization	Go development environment
Requirements
Terraform MCP server v0.3.0 or newer is required to authenticate Terraform MCP server with the registry. You must also obtain an authentication token from HCP Terraform or your Terraform Enterprise deployment so that the MCP server can present it. Refer to API tokens for instructions.

We recommend authenticating the server with the registry to ensure that communication in your Terraform environment is encrypted. Refer to Secure configuration for more information.

Run in Docker
Docker provides the most reliable and consistent way to run the Terraform MCP server across different environments. To run the server in Docker, start Docker on your system, then integrate with your AI assistant.

Enable authentication
Set the TFE_TOKEN environment variable to your HCP Terraform or Terraform Enteprise API token. Set the TFE_HOSTNAME environment variable to the URL of your Terraform Enteprise deployment. Refer to the environment variables reference for more information.


Visual Studio Code

Cursor

Claude Desktop

Amazon Q
Verify Visual Studio Code is installed.

Verify the GitHub Copilot extension is installed and chats are configured to Agent mode.

Verify MCP support enabled, refer to the VS Code MCP documentation for more information.

To use the MCP server in all workspaces, add the following configuration to your user settings JSON file:

{
  "mcp": {
    "servers": {
      "terraform": {
        "command": "docker",
        "args": [
          "run",
          "-i",
          "--rm",
          "-e", "${input:tfe_token}",
          "-e", "${input:tfe_address}",
          "hashicorp/terraform-mcp-server"
        ]
      }
    },
    "inputs": [
      {
        "type": "promptString",
        "id": "tfe_token",
        "description": "Terraform API Token",
        "password": true
      },
      {
        "type": "promptString",
        "id": "tfe_address",
        "description": "Terraform Address",
        "password": false
      }
    ]
  }
}

Alternatively, to use the server in a specific workspace, create an mcp.json file with the following configuration in your workspace's .vscode directory:

{
  "servers": {
    "terraform": {
      "command": "docker",
      "args": [
        "run",
        "-i",
        "--rm",
        "-e", "${input:tfe_token}",
        "-e", "${input:tfe_address}",
        "hashicorp/terraform-mcp-server"
      ]
    }
  },
  "inputs": [
    {
      "type": "promptString",
      "id": "tfe_token",
      "description": "Terraform API Token",
      "password": true
    },
    {
      "type": "promptString",
      "id": "tfe_address",
      "description": "Terraform Address",
      "password": false
    }
  ]
}

Run without authentication
Set the tfe_token environment variable to your HCP Terraform or Terraform Enteprise API token. Set the tfe_hostname environment variable to the URL of your Terraform Enteprise deployment. Refer to the environment variables reference for more information.


Visual Studio Code

Cursor

Claude Desktop

Amazon Q
Verify Visual Studio Code is installed.

Verify the GitHub Copilot extension is installed and chats are configured to Agent mode.

Verify MCP support enabled, refer to the VS Code MCP documentation for more information.

To use the MCP server in all workspaces, add the following configuration to your user settings JSON file:

{
  "mcp": {
    "servers": {
      "terraform": {
        "command": "docker",
        "args": [
          "run",
          "-i",
          "--rm",
          "hashicorp/terraform-mcp-server"
        ]
      }
    }
  }
}

Alternatively, to use the server in a specific workspace, create an mcp.json file with the following configuration in your workspace's .vscode directory:

{
  "servers": {
    "terraform": {
      "command": "docker",
      "args": [
        "run",
        "-i",
        "--rm",
        "hashicorp/terraform-mcp-server"
      ]
    }
  }
}

Verify the integration by opening the chat interface and selecting Agent from the mode settings.

Click the tools icon to verify that Terraform MCP server tools appear in the available tools list.

Run the compiled binary
The compiled binary option provides a lightweight installation without Docker dependencies. This method is ideal when you want to minimize resource usage or work in environments with restricted container access.

Download the binary for your operating system and architecture from the release library. Then, add the configure your client settings.

If you downloaded a supported version of the binary, you can enable authentication in the configuration. Otherwise, you can run the server without authentication.

Enable authentication
Set the tfe_token environment variable to your HCP Terraform or Terraform Enteprise API token. Set the tfe_hostname environment variable to the URL of your Terraform Enteprise deployment. Refer to the environment variables reference for more information.

Replace /path/to/terraform-mcp-server with the path to your downloaded binary.

{
  "mcp": {
    "servers": {
      "terraform": {
        "type": "stdio",
        "command": "/path/to/terraform-mcp-server",
        "env": {
          "TFE_TOKEN": "<tfe-token>"
        },
      }
    }
  }
}

Run without authentication
{
  "mcp": {
    "servers": {
      "terraform": {
        "type": "stdio",
        "command": "/path/to/terraform-mcp-server"
      }
    }
  }
}

Install from source
Installing from source gives you access to the latest features and allows for customization. This method requires a Go development environment.

Install the latest stable release.

$ go install github.com/hashicorp/terraform-mcp-server/cmd/terraform-mcp-server@latest

Alternatively, you can install the development version on main.

$ go install github.com/hashicorp/terraform-mcp-server/cmd/terraform-mcp-server@main

After installation, add the following configuration to your client.

{
  "mcp": {
    "servers": {
      "terraform": {
        "command": "/path/to/terraform-mcp-server",
        "args": ["stdio"]
      }
    }
  }
}

Replace /path/to/terraform-mcp-server with the actual path to your downloaded binary. The binary location depends on your Go installation and GOPATH configuration.

Use which terraform-mcp-server to find the installed binary path.

Start the server
You can use the terraform-mcp-server CLI and specify the transport protocol you want to use to start the server. Refer to the transport protocols reference for more information.

Start the server in stdio mode.

$ terraform-mcp-server stdio [--log-file /path/to/log]

Run the following command on the local instance to start the server in streamable-http mode:

$ terraform-mcp-server streamable-http \
  [--transport-port 8080] \
  [--transport-host 127.0.0.1] \
  [--mcp-endpoint /mcp] \
  [--log-file /path/to/log]

Instead of setting values manually, you can also use the supported environment variables. Refer to the environment variables reference for details.

Next steps
Begin prompting your AI model about Terraform configurations. Refer to Prompt an AI model for guidance on effective prompting techniques.
The server provides access to up-to-date provider documentation.
Ask for help with specific Terraform resources and modules.
Explore advanced configuration options for your specific deployment needs.
Edit this page on GitHub



Prompt a model connected to the Terraform MCP server
This topic provides example prompts for helping you write Terraform configuration after installing the Terraform model context protocol (MCP) server. Refer to Deploy the Terraform MCP server for instructions on how to deploy the server.

Overview
To trigger the MCP server tools, ask your LLM questions about your provider configuration or general questions about Terraform providers and modules. Note that for your LLM to use the server, your questions must pertain to provider configuration from the registry. The LLM uses other sources, such as content from the internet, to respond to general questions about Terraform configuration or requests to generate code.

Requirements
Verify that you have deployed the Terraform MCP server and configured your client. Refer to Deploy the Terraform MCP server for instructions.

Prompt your MCP client
Your model may still decide to use other resources to formulate responses, but you can use the following guidelines to help you create prompts that are more likely to be routed through the server:

Include the names of specific providers or provider modules. For example, use google_compute_disk in your prompt instead of the compute disk.
Use the full Terraform resource address in your query. Refer to Resource Address Reference in the Terraform CLI documentation for additional information about resource addresses.
Ask for the latest information about the provider or module.
Examples
You can use the following set of prompts as a guide to help you write your own configuration. The following responses are returned from the server using ChatGPT 4.1 in GitHub Copilot on VS Code. Your responses may vary.

Get AI-related resources from the Google provider
In the following example, the server obtains a list of Google provider document IDs so that you can decide which resources to create:

Prompt
I need help understanding what resources are available 
in the Google provider that are for AI

Request
The server sends the following request payload to the registry:

{
  "provider_Data_Type": "resources",
  "provider_Name": "google",
  "provider_Namespace": "hashicorp",
  "providerVersion": "latest",
  "serviceSlug": "ai"
}

Response
The Google Terraform provider offers several resources related to AI, primarily under the Vertex AI and Document AI services. Here are the main AI-related resources available:
 
**Vertex AI Resources**
 
- `vertex_ai_dataset`
- `vertex_ai_deployment_resource_pool`
- `vertex_ai_endpoint`
- `vertex_ai_endpoint_iam`
- `vertex_ai_feature_group`
- `vertex_ai_featurestore`
- `vertex_ai_index`
- `vertex_ai_metadata_store`
- `vertex_ai_tensorboard`
- `document_ai_processor`
- `document_ai_warehouse_document_schema`
 
These resources allow you to manage datasets, endpoints, feature stores, indexes, metadata, and more for AI/ML workflows on Google Cloud, as well as Document AI processors and schemas.

Get information about storage buckets in Azure
The following prompt gets a list of provider documentation IDs. Then, it calls the appropriate documentation for the use case:

I need help setting up storage buckets in the azure provider

Request
The server sends the following request payloads to the registry:

{
  "providerDataType": "resources",
  "providerName": "azurerm",
  "providerNamespace": "hashicorp",
  "providerVersion": "latest",
  "serviceSlug": "storage_account"
}

{
  "providerDocID": "8957547"
}

{
  "providerDocID": "8957555"
}

Response
The server retrieves several responses from each tool, including example configurations from the registry. The following response is one of the examples:

Available Documentation (top matches) for resources in Terraform provider hashicorp/azurerm version: 4.29.0
 
# azurerm_storage_account
 
Manages an Azure Storage Account.
 
## Example Usage
 
```hcl
resource "azurerm_resource_group" "example" {
  name     = "example-resources"
  location = "West Europe"
}
 
resource "azurerm_storage_account" "example" {
  name                     = "storageaccountname"
  resource_group_name      = azurerm_resource_group.example.name
  location                 = azurerm_resource_group.example.location
  account_tier             = "Standard"
  account_replication_type = "GRS"
 
  tags = {
    environment = "staging"
  }
}
```
 
To set up storage buckets in Azure using the Terraform azurerm provider, you need to use the azurerm_storage_account resource. Here’s a quick guide and example configuration:
 
1. Terraform Resource for Azure Storage Account
 
```hcl
 resource "azurerm_resource_group" "example" {
  name     = "example-resources"
  location = "West Europe"
}
 
resource "azurerm_storage_account" "example" {
  name                     = "storageaccountname" # must be globally unique, lowercase
  resource_group_name      = azurerm_resource_group.example.name
  location                 = azurerm_resource_group.example.location
  account_tier             = "Standard"           # or "Premium"
  account_replication_type = "GRS"                # or "LRS", "RAGRS", "ZRS", etc.
 
  tags = {
   environment = "staging"
  }
}
```

Get help creating an IBM VM
The following prompt gets a list of modules:

Is there a module to help with setting up an IBM VM?

Request
The server sends the following request payload:

{
  "moduleQuery": "ibm vm"
}

Response
The client prints the following response using the context acquired from the MCP server:

Yes, there is a Terraform module to help with setting up an IBM VM:
 
- IBM VM Module
- ID: intel/ibm-vm/intel/1.2.2
- Description: Intel Cloud Optimization Module - IBM VM
- Module Version: 1.2.2
- Namespace: intel
- Source: GitHub - intel/terraform-intel-ibm-vm
 
You can use this module to set up and manage IBM VMs with Terraform. 
 
If you need more details or usage examples, let me know.


