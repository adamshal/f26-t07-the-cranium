#pragma once
#include <QDir>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QPointer>
#include <QProcess>
#include <QRegularExpression>
#include <QSaveFile>
#include <QStorageInfo>
#include <QTimer>
#include <QThreadPool>
#include <QtConcurrentRun>
#include <functional>
#include <memory>
#include <utility>

namespace rx3 {
// Called on a worker. History belongs on internal storage, never in export.pdb.
inline QString saveLocalHistory(const QString& base, const QString& session,
        const QString& name, const QJsonArray& tracks) {
    if (!QRegularExpression("^[a-fA-F0-9-]{32,38}$").match(session).hasMatch())
        return "Invalid history session.";
    if (tracks.size()>50000 || !QDir().mkpath(base)) return "Cannot save local history.";
    QSaveFile file(QDir(base).filePath(session+".json"));file.setDirectWriteFallback(false);
    const auto bytes=QJsonDocument(QJsonObject{{"session",session},{"name",name},{"tracks",tracks}}).toJson();
    if(!file.open(QIODevice::WriteOnly)||file.write(bytes)!=bytes.size()||!file.commit()) return file.errorString();
    return {};
}
inline QFuture<QString> saveLocalHistoryAsync(const QString& appDataDirectory,
        const QString& session, const QString& name, const QJsonArray& tracks,
        QThreadPool* pool = QThreadPool::globalInstance()) {
    // Materialize an owning QString BEFORE crossing the worker boundary.
    // With QT_USE_QSTRINGBUILDER, auto(path() + suffix) holds references to a
    // destroyed temporary and later causes invalid allocations/path contents.
    const QString base = QDir(appDataDirectory).filePath(QStringLiteral("cranium-history"));
    return QtConcurrent::run(pool, [base, session, name, tracks] {
        return saveLocalHistory(base, session, name, tracks);
    });
}
inline QString usbDisk(const QByteArray& device) {
    const auto match=QRegularExpression("^/dev/(sd[a-z]+)(?:[0-9]+)?$").match(QString::fromLocal8Bit(device));
    return match.hasMatch()?match.captured(1):QString();
}
inline bool sameUsbDisk(const QByteArray& first,const QByteArray& second) {
    const auto disk=usbDisk(first);return !disk.isEmpty() && disk==usbDisk(second);
}
inline QString ejectRefusal(const QString& root,const QByteArray& device,bool busy) {
    if(busy) return "Stop this USB's decks before ejecting. Stop recording first.";
    if(QDir::cleanPath(root)!=root || !(root.startsWith("/media/")||root.startsWith("/run/media/")) || usbDisk(device).isEmpty())
        return "Select a mounted music USB in SOURCE first.";
    return {};
}
using StorageNotice=std::function<void(QString)>;
// A typed acknowledgement is required, not just a process exit code. All I/O is
// asynchronous; the helper validates the physical drive and every partition.
inline void storageAction(QObject* owner,const QStringList& arguments,StorageNotice progress,
        StorageNotice complete,const QString& helper=QStringLiteral("/usr/local/bin/cranium-storage"),int deadline=90000) {
#if defined(Q_OS_LINUX)
    auto* process=new QProcess(owner);auto* timer=new QTimer(process);timer->setSingleShot(true);
    auto done=std::make_shared<bool>(false);auto buffer=std::make_shared<QByteArray>();
    auto result=std::make_shared<QJsonObject>();
    const auto consume=[process,buffer,result,progress] {
        buffer->append(process->readAllStandardOutput());
        while(buffer->contains('\n')) {
            const int end=buffer->indexOf('\n');const auto line=buffer->left(end);buffer->remove(0,end+1);
            const auto document=QJsonDocument::fromJson(line);
            if(!document.isObject())continue;
            const auto object=document.object();
            if(object["status"]=="progress") {if(progress)progress(object["message"].toString());}
            else *result=object;
        }
        if(buffer->size()>32768)buffer->clear();
    };
    const auto finish=[process,timer,done,complete](QString error) {
        if(std::exchange(*done,true))return;timer->stop();complete(error);process->deleteLater();
    };
    QObject::connect(process,&QProcess::readyReadStandardOutput,owner,consume);
    QObject::connect(process,qOverload<int,QProcess::ExitStatus>(&QProcess::finished),owner,
        [process,result,consume,finish,arguments](int code,QProcess::ExitStatus status) {
            consume();
            if(code==0 && status==QProcess::NormalExit && (*result)["status"]=="safe" &&
                    (*result)["operation"]==arguments.value(0) && (*result)["drives"].isDouble() &&
                    (*result)["drives"].toInt(-1)>=0 && (arguments.value(0)!="eject" || (*result)["drives"].toInt()==1)) {
                finish({});return;
            }
            auto error=(*result)["message"].toString();
            if(error.isEmpty())error="USB removal was not confirmed. Keep it connected. "+QString::fromLocal8Bit(process->readAllStandardError()).left(160);
            finish(error);
        });
    QObject::connect(process,&QProcess::errorOccurred,owner,[finish](QProcess::ProcessError error){if(error==QProcess::FailedToStart)finish("USB safety service is unavailable. Keep power connected.");});
    QObject::connect(timer,&QTimer::timeout,owner,[process,finish]{process->kill();finish("USB removal timed out. Keep power connected and try again.");});
    QStringList args{helper};args.append(arguments);process->start("/usr/bin/python3",args);timer->start(deadline);
#else
    Q_UNUSED(owner);Q_UNUSED(arguments);Q_UNUSED(progress);Q_UNUSED(helper);Q_UNUSED(deadline);
    complete("USB removal is available on the CRANIUM device.");
#endif
}
inline void unmountMusicUsb(QObject* owner,const QString& root,const QByteArray& device,
        StorageNotice complete,StorageNotice progress={}) {
    const QStorageInfo volume(root);
    if(!volume.isValid()||!volume.isReady()||QDir::cleanPath(volume.rootPath())!=QDir::cleanPath(root)||volume.device()!=device) {
        complete("USB changed; select it again.");return;
    }
    storageAction(owner,{"eject",QString::fromLocal8Bit(device),"--mount",root},progress,complete);
}
// Only a successful verified USB stage is permitted to request OS power-off.
inline void shutdownAfterUsb(QObject* owner,std::function<void()> unload,
        std::function<void(StorageNotice,StorageNotice)> prepare,
        std::function<void(StorageNotice)> powerOff,StorageNotice progress,StorageNotice complete,
        int settleMs=500) {
    if(progress)progress("Closing tracks before safely removing USBs…");
    unload();
    QTimer::singleShot(settleMs,owner,[prepare,powerOff,progress,complete] {
        prepare(progress,[powerOff,progress,complete](QString error) {
            if(!error.isEmpty()){complete(error);return;}
            if(progress)progress("USBs safely unmounted. Shutting down… keep power connected.");
            powerOff(complete);
        });
    });
}
}
