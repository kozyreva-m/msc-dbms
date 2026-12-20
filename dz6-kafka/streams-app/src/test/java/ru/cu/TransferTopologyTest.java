package ru.cu;

import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.TopologyTestDriver;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Properties;

import static org.junit.jupiter.api.Assertions.assertEquals;

class TransferTopologyTest {

    private final TransferStreamsApp.Config config =
            new TransferStreamsApp.Config("dummy:9092", "transfers", "test", "exactly_once");

    private TopologyTestDriver driver() {
        Properties props = TransferStreamsApp.streamsProperties(config);
        props.put(StreamsConfig.PROCESSING_GUARANTEE_CONFIG, StreamsConfig.AT_LEAST_ONCE);
        return new TopologyTestDriver(TransferStreamsApp.buildTopology(config), props);
    }

    @Test
    void duplicatesAreRejectedAndBalancesAccumulate() {
        try (TopologyTestDriver driver = driver()) {
            TestInputTopic<String, String> transfers = driver.createInputTopic(
                    "transfers", new StringSerializer(), new StringSerializer(), Instant.EPOCH, Duration.ofSeconds(1));
            TestOutputTopic<String, String> ledger = driver.createOutputTopic(
                    "test.ledger", new StringDeserializer(), new StringDeserializer());
            TestOutputTopic<String, String> balances = driver.createOutputTopic(
                    "test.balances", new StringDeserializer(), new StringDeserializer());
            TestOutputTopic<String, String> duplicates = driver.createOutputTopic(
                    "test.duplicates", new StringDeserializer(), new StringDeserializer());

            transfers.pipeInput("tx-00001", "cash a001 100");
            transfers.pipeInput("tx-00002", "a001 a002 30");
            transfers.pipeInput("tx-00001", "cash a001 100");

            assertEquals(List.of(
                    KeyValue.pair("cash", "tx-00001 -100"),
                    KeyValue.pair("a001", "tx-00001 +100"),
                    KeyValue.pair("a001", "tx-00002 -30"),
                    KeyValue.pair("a002", "tx-00002 +30")), ledger.readKeyValuesToList());
            assertEquals(Map.of("cash", "-100", "a001", "70", "a002", "30"), balances.readKeyValuesToMap());
            assertEquals(List.of(KeyValue.pair("tx-00001", "cash a001 100")), duplicates.readKeyValuesToList());
        }
    }

    @Test
    void identifierIsForgottenAfterRetention() {
        try (TopologyTestDriver driver = driver()) {
            TestInputTopic<String, String> transfers = driver.createInputTopic(
                    "transfers", new StringSerializer(), new StringSerializer());
            TestOutputTopic<String, String> duplicates = driver.createOutputTopic(
                    "test.duplicates", new StringDeserializer(), new StringDeserializer());

            Instant start = Instant.EPOCH;
            transfers.pipeInput("tx-00001", "cash a001 100", start);
            transfers.pipeInput("tx-00001", "cash a001 100", start.plusSeconds(30));
            transfers.pipeInput("tx-00002", "cash a002 5", start.plus(TransferStreamsApp.DEDUP_RETENTION).plusSeconds(60));
            transfers.pipeInput("tx-00001", "cash a001 100", start.plus(TransferStreamsApp.DEDUP_RETENTION).plusSeconds(61));

            assertEquals(1, duplicates.readKeyValuesToList().size());
        }
    }
}
