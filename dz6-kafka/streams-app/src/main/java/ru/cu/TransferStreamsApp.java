package ru.cu;

import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.config.TopicConfig;
import org.apache.kafka.common.serialization.Serde;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.KafkaStreams;
import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.kstream.Branched;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.Grouped;
import org.apache.kafka.streams.kstream.KStream;
import org.apache.kafka.streams.kstream.Materialized;
import org.apache.kafka.streams.kstream.Named;
import org.apache.kafka.streams.kstream.Produced;
import org.apache.kafka.streams.processor.StateRestoreListener;
import org.apache.kafka.streams.state.Stores;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.CountDownLatch;

/**
 * Сервис переводов между счетами на Kafka Streams – заготовка домашней работы по неделям 13–14.
 * <p/>
 * Параметры передаются переменными окружения (их задаёт сервис streams в compose.yaml):
 *   BOOTSTRAP      адреса брокеров
 *   INPUT_TOPIC    входной топик, по умолчанию transfers
 *   OUTPUT_PREFIX  префикс выходных топиков: <префикс>.ledger, <префикс>.balances, <префикс>.duplicates
 *   GUARANTEE      at_least_once или exactly_once
 * <p/>
 * Сборка: mvn package, результат – target/transfers-streams.jar.
 */
public class TransferStreamsApp {

    static final String DEDUP_STORE = "dedup-store";
    static final String BALANCES_STORE = "balances-store";
    static final Duration DEDUP_RETENTION = Duration.ofMinutes(2);
    static final Duration DEDUP_CLEANUP_INTERVAL = Duration.ofSeconds(30);

    record Config(String bootstrap, String inputTopic, String outputPrefix, String guarantee) {

        static Config fromEnv() {
            return new Config(
                env("BOOTSTRAP", "kafka-1:9092,kafka-2:9092,kafka-3:9092"),
                env("INPUT_TOPIC", "transfers"),
                env("OUTPUT_PREFIX", null),
                env("GUARANTEE", "exactly_once")
            );
        }

        String ledgerTopic() { return outputPrefix + ".ledger"; }
        String balancesTopic() { return outputPrefix + ".balances"; }
        String duplicatesTopic() { return outputPrefix + ".duplicates"; }

        private static String env(String name, String defaultValue) {
            String value = System.getenv(name);
            if (value == null || value.isBlank()) {
                if (defaultValue == null) {
                    throw new IllegalArgumentException("Не задана переменная окружения " + name);
                }
                return defaultValue;
            }
            return value;
        }
    }

    public static void main(String[] args) throws InterruptedException {
        Config config = Config.fromEnv();
        System.out.println("Запуск: " + config);

        Topology topology = buildTopology(config);
        System.out.println(topology.describe());

        KafkaStreams streams = new KafkaStreams(topology, streamsProperties(config));
        streams.setStateListener((newState, oldState) ->
                System.out.println("Состояние приложения: " + oldState + " -> " + newState));
        streams.setGlobalStateRestoreListener(new StateRestoreListener() {
            @Override
            public void onRestoreStart(TopicPartition partition, String store, long startOffset, long endOffset) {
                System.out.printf("Восстановление %s из %s: оффсеты %d..%d%n", store, partition, startOffset, endOffset);
            }

            @Override
            public void onBatchRestored(TopicPartition partition, String store, long batchEndOffset, long numRestored) {
            }

            @Override
            public void onRestoreEnd(TopicPartition partition, String store, long totalRestored) {
                System.out.printf("Восстановление %s из %s завершено: %d записей%n", store, partition, totalRestored);
            }
        });

        CountDownLatch stopped = new CountDownLatch(1);
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            streams.close(Duration.ofSeconds(30));
            stopped.countDown();
        }));
        streams.start();
        stopped.await();
    }

    static Properties streamsProperties(Config config) {
        Properties props = new Properties();
        props.put(StreamsConfig.APPLICATION_ID_CONFIG, "transfers-" + config.outputPrefix());
        props.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, config.bootstrap());
        props.put(StreamsConfig.PROCESSING_GUARANTEE_CONFIG, processingGuarantee(config.guarantee()));
        props.put(StreamsConfig.REPLICATION_FACTOR_CONFIG, 3);
        props.put(StreamsConfig.topicPrefix(TopicConfig.MIN_IN_SYNC_REPLICAS_CONFIG), 2);
        props.put(StreamsConfig.STATESTORE_CACHE_MAX_BYTES_CONFIG, 0);
        props.put(StreamsConfig.DEFAULT_KEY_SERDE_CLASS_CONFIG, Serdes.StringSerde.class);
        props.put(StreamsConfig.DEFAULT_VALUE_SERDE_CLASS_CONFIG, Serdes.StringSerde.class);
        return props;
    }

    static String processingGuarantee(String guarantee) {
        return switch (guarantee) {
            case "exactly_once" -> StreamsConfig.EXACTLY_ONCE_V2;
            case "at_least_once" -> StreamsConfig.AT_LEAST_ONCE;
            default -> throw new IllegalArgumentException("Неизвестная гарантия: " + guarantee);
        };
    }

    static Topology buildTopology(Config config) {
        Serde<String> strings = Serdes.String();
        StreamsBuilder builder = new StreamsBuilder();

        builder.addStateStore(Stores.keyValueStoreBuilder(
                Stores.persistentKeyValueStore(DEDUP_STORE), strings, Serdes.Long()));

        KStream<String, DedupProcessor.Result> checked = builder
                .stream(config.inputTopic(), Consumed.with(strings, strings).withName("transfers-source"))
                .process(DedupProcessor::new, Named.as("dedup"), DEDUP_STORE);

        Map<String, KStream<String, DedupProcessor.Result>> branches = checked
                .split(Named.as("dedup-"))
                .branch((transferId, result) -> result.duplicate(), Branched.as("duplicates"))
                .defaultBranch(Branched.as("new"));

        branches.get("dedup-duplicates")
                .mapValues(DedupProcessor.Result::transfer, Named.as("duplicate-value"))
                .to(config.duplicatesTopic(), Produced.with(strings, strings).withName("duplicates-sink"));

        KStream<String, String> postings = branches.get("dedup-new")
                .flatMap((transferId, result) -> postings(transferId, result.transfer()), Named.as("postings"));

        postings.to(config.ledgerTopic(), Produced.with(strings, strings).withName("ledger-sink"));

        postings
                .groupByKey(Grouped.with("postings-by-account", strings, strings))
                .aggregate(
                        () -> 0L,
                        (account, posting, balance) -> balance + postingAmount(posting),
                        Named.as("balance"),
                        Materialized.<String, Long>as(Stores.persistentKeyValueStore(BALANCES_STORE))
                                .withKeySerde(strings)
                                .withValueSerde(Serdes.Long()))
                .toStream(Named.as("balance-changes"))
                .mapValues(balance -> Long.toString(balance), Named.as("balance-value"))
                .to(config.balancesTopic(), Produced.with(strings, strings).withName("balances-sink"));

        return builder.build();
    }

    static List<KeyValue<String, String>> postings(String transferId, String transfer) {
        String[] fields = transfer.trim().split("\\s+");
        String from = fields[0];
        String to = fields[1];
        String amount = fields[2];
        return List.of(
                KeyValue.pair(from, transferId + " -" + amount),
                KeyValue.pair(to, transferId + " +" + amount));
    }

    static long postingAmount(String posting) {
        return Long.parseLong(posting.substring(posting.indexOf(' ') + 1));
    }
}
