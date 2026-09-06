import json
import logging
import asyncio
import time
import aio_pika
from typing import Dict, Any

from ai_engine.contracts import ExecutionContract, ObservationContract

logger = logging.getLogger("ai_workers.validation_worker")

class ValidationWorker:
    """
    Listens to the Capability Bus for 'ValidationWorker' targets.
    Validates JSON output against a given schema.
    Emits ObservationContract back to the reflection engine.
    """
    def __init__(self, amqp_url: str = "amqp://guest:guest@localhost/"):
        self.amqp_url = amqp_url
        self.connection = None
        self.channel = None

    async def connect(self):
        self.connection = await aio_pika.connect_robust(self.amqp_url)
        self.channel = await self.connection.channel()
        
        # Connect to Capability Bus Exchange
        self.bus_exchange = await self.channel.declare_exchange(
            "ai_control_plane", aio_pika.ExchangeType.TOPIC, durable=True
        )
        
        # Dedicated queue for ValidationWorker Execution Contracts
        self.queue = await self.channel.declare_queue("queue.validation_worker", durable=True)
        # Bind specifically to capabilities targeting the bus
        await self.queue.bind(self.bus_exchange, routing_key="capability.bus")

    def _validate_schema(self, data: Dict[str, Any], schema: Dict[str, Any]) -> bool:
        """Mock JSON schema validation."""
        # For a real implementation, use jsonschema library.
        # This is a stubbed implementation that assumes success if data is a dict.
        return isinstance(data, dict)

    async def _handle_execution(self, message: aio_pika.IncomingMessage):
        async with message.process():
            try:
                data = json.loads(message.body.decode())
                if "capability" not in data:
                    return
                    
                contract = ExecutionContract.model_validate(data)
                
                # Check if this capability is for us
                if contract.capability.target_worker != "ValidationWorker":
                    return
                    
                cap_name = contract.capability.capability_name
                args = contract.capability.arguments
                
                logger.info(f"[ValidationWorker] Executing Capability: {cap_name}")
                start_time = time.time()
                
                result_data = {}
                success = False
                error_message = None
                
                if cap_name == "ValidateJSON":
                    json_data = args.get("json_data", {})
                    schema = args.get("schema", {})
                    
                    is_valid = self._validate_schema(json_data, schema)
                    result_data["is_valid"] = is_valid
                    
                    if not is_valid:
                        result_data["validation_errors"] = ["Data does not match schema."]
                    
                    success = is_valid
                else:
                    error_message = f"Unsupported capability: {cap_name}"
                
                latency = (time.time() - start_time) * 1000
                
                # Build the Observation Contract
                observation = ObservationContract(
                    context=contract.context,
                    capability_name=cap_name,
                    success=success,
                    result_data=result_data,
                    error_message=error_message,
                    latency_ms=latency
                )
                
                await self._dispatch_observation(observation)
                
            except Exception as e:
                logger.error(f"[ValidationWorker] Execution failed: {e}", exc_info=True)

    async def _dispatch_observation(self, obs: ObservationContract):
        message_body = obs.model_dump_json()
        await self.bus_exchange.publish(
            aio_pika.Message(
                body=message_body.encode('utf-8'),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                content_type="application/json"
            ),
            routing_key="runtime.observation"
        )
        logger.info(f"[ValidationWorker] Emitted Observation for {obs.capability_name} (Success: {obs.success})")

    async def run(self):
        await self.connect()
        await self.queue.consume(self._handle_execution)
        logger.info("[ValidationWorker] Listening for Execution Contracts...")
        try:
            await asyncio.Future()
        finally:
            pass

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    worker = ValidationWorker()
    asyncio.run(worker.run())
