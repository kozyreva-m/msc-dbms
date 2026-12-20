package ru.cu;

import org.apache.kafka.streams.KeyValue;
import org.apache.kafka.streams.processor.PunctuationType;
import org.apache.kafka.streams.processor.api.Processor;
import org.apache.kafka.streams.processor.api.ProcessorContext;
import org.apache.kafka.streams.processor.api.Record;
import org.apache.kafka.streams.state.KeyValueIterator;
import org.apache.kafka.streams.state.KeyValueStore;

import java.util.ArrayList;
import java.util.List;

/**
 * Отбраковка дублей: идентификатор перевода хранится в хранилище состояния вместе с меткой времени записи
 * и удаляется, когда по времени потока прошло больше DEDUP_RETENTION.
 */
public class DedupProcessor implements Processor<String, String, String, DedupProcessor.Result> {

    record Result(boolean duplicate, String transfer) {
    }

    private ProcessorContext<String, Result> context;
    private KeyValueStore<String, Long> seen;

    @Override
    public void init(ProcessorContext<String, Result> context) {
        this.context = context;
        this.seen = context.getStateStore(TransferStreamsApp.DEDUP_STORE);
        context.schedule(TransferStreamsApp.DEDUP_CLEANUP_INTERVAL, PunctuationType.STREAM_TIME, this::removeExpired);
    }

    @Override
    public void process(Record<String, String> record) {
        boolean duplicate = seen.get(record.key()) != null;
        if (!duplicate) {
            seen.put(record.key(), record.timestamp());
        }
        context.forward(record.withValue(new Result(duplicate, record.value())));
    }

    private void removeExpired(long streamTime) {
        long oldestAllowed = streamTime - TransferStreamsApp.DEDUP_RETENTION.toMillis();
        List<String> expired = new ArrayList<>();
        try (KeyValueIterator<String, Long> all = seen.all()) {
            while (all.hasNext()) {
                KeyValue<String, Long> entry = all.next();
                if (entry.value < oldestAllowed) {
                    expired.add(entry.key);
                }
            }
        }
        expired.forEach(seen::delete);
    }
}
