import "@typespec/http";
import "@typespec/openapi";

using TypeSpec.Http;
using TypeSpec.OpenAPI;

@service(#{ title: "Email Pilot" })
namespace EmailPilot;

model Email {
  @minLength(1) id: string;
  subject: string;
}

enum ReceiptStatus { pending, processed }

model Receipt {
  status: ReceiptStatus;
  @minLength(1) taskId?: string;
}

model Problem {
  error: string;
}

model BadRequest {
  @statusCode status: 400;
  @body body: Problem;
}

model Conflict {
  @statusCode status: 409;
  @body body: Problem;
}

@route("/emails")
@post
@operationId("receiveEmail")
op receiveEmail(@header("X-Tenant") @minLength(1) tenant: string, @body email: Email): Receipt | BadRequest | Conflict;
