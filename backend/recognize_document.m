#import <Foundation/Foundation.h>
#import <CoreImage/CoreImage.h>
#import <ImageIO/ImageIO.h>
#import <Vision/Vision.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) {
            fprintf(stderr, "Usage: recognize_document <image>\n");
            return 2;
        }

        NSString *path = [NSString stringWithUTF8String:argv[1]];
        NSURL *url = [NSURL fileURLWithPath:path];
        VNRecognizeTextRequest *request = [[VNRecognizeTextRequest alloc] init];
        request.recognitionLevel = VNRequestTextRecognitionLevelAccurate;
        request.usesLanguageCorrection = NO;
        request.recognitionLanguages = @[@"pl-PL", @"en-US"];
        request.minimumTextHeight = 0.008;

        CIImage *ciImage = [CIImage imageWithContentsOfURL:url options:@{kCIImageApplyOrientationProperty: @YES}];
        if (!ciImage) {
            fprintf(stderr, "Cannot decode image\n");
            return 3;
        }
        VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithCIImage:ciImage options:@{}];
        NSError *error = nil;
        BOOL success = [handler performRequests:@[request] error:&error];
        if (!success) {
            fprintf(stderr, "OCR failed: %s\n", error.localizedDescription.UTF8String);
            return 4;
        }

        NSMutableArray *blocks = [NSMutableArray array];
        for (VNRecognizedTextObservation *observation in request.results) {
            VNRecognizedText *candidate = [[observation topCandidates:1] firstObject];
            if (!candidate) continue;
            CGRect box = observation.boundingBox;
            [blocks addObject:@{
                @"text": candidate.string,
                @"confidence": @(candidate.confidence),
                @"x": @(box.origin.x),
                @"y": @(box.origin.y),
                @"width": @(box.size.width),
                @"height": @(box.size.height)
            }];
        }
        [blocks sortUsingComparator:^NSComparisonResult(NSDictionary *a, NSDictionary *b) {
            double ay = [a[@"y"] doubleValue], by = [b[@"y"] doubleValue];
            if (fabs(ay - by) > 0.012) return ay > by ? NSOrderedAscending : NSOrderedDescending;
            return [a[@"x"] doubleValue] < [b[@"x"] doubleValue] ? NSOrderedAscending : NSOrderedDescending;
        }];

        NSData *json = [NSJSONSerialization dataWithJSONObject:@{@"blocks": blocks} options:0 error:&error];
        if (!json) {
            fprintf(stderr, "JSON failed: %s\n", error.localizedDescription.UTF8String);
            return 5;
        }
        fwrite(json.bytes, 1, json.length, stdout);
    }
    return 0;
}
